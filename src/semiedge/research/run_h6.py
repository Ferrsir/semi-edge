"""Run H6 (spec ``docs/specifications/h6_ml_multiday.md``).

``validate --data-dir data/h6``
    Writes ``docs/research/evidence/h6-validation.md`` (dispositions, counts and full SHA-256 per
    file). Committed before any statistic.
``develop --data-dir data/h6 --output <dir>``
    Per hold: walk-forward on D (bars cut at 2022-12-30), threshold, final model.
``freeze --develop <dir>``
    Writes ``docs/research/evidence/h6-freeze.json``; committed before the test.
``test --data-dir data/h6 --develop <dir> --output <dir>``
    Verifies the committed freeze and engine identity and rebuilds every surviving model from D
    before any V-session quantity is computed; scores every V trigger before any V outcome; then
    applies W1..W6 per hold.

The model, its settings and the shared guards are H5's (``run_h5``). Nothing here trades.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import pickle
import sys
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.schema import Adjustment, DataFeed, DataSource
from semiedge.research import h6
from semiedge.research.run_h5 import (
    MIN_TRAIN,
    ROOT,
    THRESHOLDS,
    H5FailedError,
    _git,
    _sha,
    _write,
    auc,
    choose_threshold,
    committed,
    describe,
    model,
    reading,
)

START, D_END = date(2016, 1, 4), date(2022, 12, 30)
V_START, V_END = date(2023, 1, 3), date(2026, 11, 27)
FOLDS = tuple((tuple(range(2016, test)), test) for test in (2019, 2020, 2021, 2022))
SEED = 20261130
DRAWS = 10_000
BLOCK = 10
LOWER_PCT = 100 * 0.10 / 3
W_MIN_EVENTS = 100
MAX_MISSING_SHARE = 0.05
SYMBOLS = (*h6.U60H, h6.BENCH)
SPEC = ROOT / "docs/specifications/h6_ml_multiday.md"
VALIDATION = ROOT / "docs/research/evidence/h6-validation.md"
FREEZE = ROOT / "docs/research/evidence/h6-freeze.json"
LOCK = ROOT / "uv.lock"
ENGINE_PATHS = (
    "src/semiedge/research/h6.py", "src/semiedge/research/run_h6.py",
    "src/semiedge/research/run_h5.py", "src/semiedge/research/h5.py", "src/semiedge/data",
    "pyproject.toml", "uv.lock",
)  # fmt: skip
NOT_OK = ("unfillable", "unscorable_stock", "unscorable_benchmark")


class H6FailedError(H5FailedError):
    """A rule of the H6 spec ends a hold or the test."""


# ------------------------------------------------------------------ model on H6's 16 features


def fit(train: pd.DataFrame) -> Any:
    """H5's model and rules (spec, "Model") on H6's 16 features (F-691)."""
    ok = train[train["status"] == "ok"]
    if len(ok) < MIN_TRAIN or ok["y"].nunique() < 2:
        raise H6FailedError(
            f"training set has {len(ok)} labeled events and {ok['y'].nunique()} class(es)"
        )
    x = ok[list(h6.FEATURES)].to_numpy(dtype="float64", copy=True)
    empty = ~np.isfinite(x).any(axis=0)
    x[:, empty] = 0.0  # the empty-feature rule (spec, F-629)
    m = model()
    m.fit(x, ok["y"].to_numpy())
    m.h6_empty_features_ = [f for f, e in zip(h6.FEATURES, empty, strict=True) if e]
    return m


def score(m: Any, ev: pd.DataFrame) -> np.ndarray:
    if ev.empty:
        return np.empty(0)
    out: np.ndarray = m.predict_proba(ev[list(h6.FEATURES)].to_numpy(dtype="float64"))[:, 1]
    return out


def importance(m: Any, test: pd.DataFrame) -> dict[str, float] | None:
    from sklearn.inspection import permutation_importance  # noqa: PLC0415

    ok = test[test["status"] == "ok"]
    if ok["y"].nunique() < 2:
        return None
    r = permutation_importance(m, ok[list(h6.FEATURES)].to_numpy(dtype="float64"),
                               ok["y"].to_numpy(), scoring="roc_auc", n_repeats=10,
                               random_state=SEED)  # fmt: skip
    return {f: float(v) for f, v in zip(h6.FEATURES, r.importances_mean, strict=True)}


def summary(ev: pd.DataFrame, scores: np.ndarray, threshold: float) -> dict[str, Any]:
    """Counts per status, for all and for selected events (F-692), and R descriptions."""
    selected = scores >= threshold
    status = ev["status"].to_numpy()
    acc = ev[selected & (status == "ok")]
    out: dict[str, Any] = {"events": len(ev), "selected": int(selected.sum()),
                           "accepted": len(acc)}  # fmt: skip
    for st in NOT_OK:
        out[st] = int((status == st).sum())
        out[f"selected_{st}"] = int((selected & (status == st)).sum())
    out["not_ok"] = int(np.isin(status, NOT_OK).sum())
    out["selected_not_ok"] = int((selected & np.isin(status, NOT_OK)).sum())
    out["mean_R"] = float(acc["R"].mean()) if len(acc) else None
    out["mean_R_stress"] = float(acc["R_stress"].mean()) if len(acc) else None
    out["accepted_R"] = describe(acc)
    return out


def distributions(view: pd.DataFrame, sc: np.ndarray, thr: float) -> dict[str, Any]:
    """Accepted and all scorable events: overall, by year, by stock and by weekday (F-693)."""
    v = view.assign(selected=sc >= thr, year=pd.to_datetime(view["session"]).dt.year,
                    weekday=[d.weekday() for d in view["session"]])  # fmt: skip
    ok = v[v["status"] == "ok"]
    out: dict[str, Any] = {"overall": {"accepted": describe(ok[ok["selected"]]),
                                       "all": describe(ok)}}  # fmt: skip
    for key in ("year", "symbol", "weekday"):
        out[key] = {str(k): {"accepted": describe(g[g["selected"]]), "all": describe(g)}
                    for k, g in ok.groupby(key)}  # fmt: skip
    return out


# ------------------------------------------------------------------ data


def _path(data_dir: Path, sym: str) -> Path:
    return data_dir / "raw" / "bars" / "daily" / "feed=sip" / "adjustment=split" / f"{sym}.parquet"


def read_raw(data_dir: Path, sym: str, *, until: date | None = None) -> pd.DataFrame:
    """The raw rows of one file, with provenance checked, before any disposition (F-696).

    With ``until``, only rows dated on or before it are decoded (F-697).
    """
    path = _path(data_dir, sym)
    filters = [("session", "<=", pd.Timestamp(until))] if until is not None else None
    with reading(str(path)):
        frame = pd.read_parquet(path, filters=filters)
    prov = {k: set(frame[k].astype(str)) for k in ("source", "feed", "adjustment")}
    expected = {"source": {DataSource.ALPACA.value}, "feed": {DataFeed.SIP.value},
                "adjustment": {Adjustment.SPLIT.value}}  # fmt: skip
    if len(frame) and prov != expected:
        raise H6FailedError(f"{sym}: rows are not Alpaca SIP split-adjusted bars")
    fetched = frame["fetched_at"] if len(frame) else pd.Series(dtype="datetime64[ns, UTC]")
    aware = isinstance(fetched.dtype, pd.DatetimeTZDtype)
    if len(frame) and (not aware or fetched.isna().any()):  # F-700: as the store requires
        raise H6FailedError(f"{sym}: fetch times must be present and timezone-aware")
    return frame


def load(
    data_dir: Path, sessions: list[date], *, until: date | None = None
) -> tuple[dict[str, h6.Bars], dict[str, Any]]:
    """Cleaned bars for U60H and SPY on ``sessions``, the spec's dispositions applied."""
    bars, facts = {}, {}
    for sym in SYMBOLS:
        frame = read_raw(data_dir, sym, until=until)
        bars[sym], v = h6.clean(frame, sessions)
        fetched = sorted(set(frame["fetched_at"].astype(str))) if len(frame) else []
        facts[sym] = {**v.__dict__, "fetched_at": fetched}
    return bars, facts


def validation_hashes() -> dict[str, str]:
    committed(VALIDATION)
    with reading(str(VALIDATION)):
        rows = [ln.split("|") for ln in VALIDATION.read_text("utf-8").splitlines()]
    return {r[1].strip(): r[-2].strip().strip("`") for r in rows
            if len(r) > 3 and r[1].strip() in SYMBOLS}  # fmt: skip


def check_inputs(data_dir: Path) -> None:
    """Every input file matches the committed validation report's full SHA-256."""
    expected = validation_hashes()
    for sym in SYMBOLS:
        path = _path(data_dir, sym)
        with reading(str(path)):
            digest = _sha(path)
        if expected.get(sym) != digest:
            raise H6FailedError(f"{sym}: input differs from its validated file")


def sessions_between(start: date, end: date) -> list[date]:
    return TradingCalendar("XNYS").sessions_in_range(start, end)


# ------------------------------------------------------------------ development


def usable_for_development(view: pd.DataFrame, sessions: list[date]) -> pd.DataFrame:
    """F-621: only events whose exit session is on or before 2022-12-30."""
    last = max(i for i, s in enumerate(sessions) if s <= D_END)
    return view[view["exit_day"] <= last]


def fold_train(view: pd.DataFrame, sessions: list[date], years: tuple[int, ...], test: int
               ) -> pd.DataFrame:  # fmt: skip
    """Training events of a fold: in the training years, exiting before the test year starts."""
    first_test = min(i for i, s in enumerate(sessions) if s.year == test)
    year = pd.to_datetime(view["session"]).dt.year
    return view[year.isin(years) & (view["exit_day"] < first_test)]


def develop_hold(ev: pd.DataFrame, sessions: list[date], h: int, out: Path) -> dict[str, Any]:
    view = h6.hold_view(ev, h)
    rep: dict[str, Any] = {"status_counts": {str(k): int(v) for k, v in
                                             view["status"].value_counts().items()}}  # fmt: skip
    dev = usable_for_development(view, sessions)
    rep["left_out_exit_after_D"] = len(view) - len(dev)
    year = pd.to_datetime(dev["session"]).dt.year
    folds, parts, scores = [], [], []
    try:
        for years, test in FOLDS:
            m = fit(fold_train(dev, sessions, years, test))
            tst = dev[year == test].reset_index(drop=True)
            sc = score(m, tst)
            folds.append({"train": list(years), "test": test, "auc": auc(tst, sc),
                          "empty_features_in_training": m.h6_empty_features_,
                          "by_threshold": {f"{t:.2f}": summary(tst, sc, t)
                                           for t in THRESHOLDS}})  # fmt: skip
            parts.append(tst)
            scores.append(sc)
            m_last, t_last = m, tst
        rep["folds"] = folds
        oof, oof_sc = pd.concat(parts, ignore_index=True), np.concatenate(scores)
        pooled = {t: summary(oof, oof_sc, t) for t in THRESHOLDS}
        rep["pooled_by_threshold"] = {f"{t:.2f}": v for t, v in pooled.items()}
        rep["pooled_distributions"] = {f"{t:.2f}": distributions(oof, oof_sc, t)
                                       for t in THRESHOLDS}  # fmt: skip
        rep["permutation_importance_2022"] = importance(m_last, t_last)
        best = choose_threshold(pooled)
        if best is None:
            rep["failed"] = "no threshold with 300 accepted events and mean R > 0"
            return rep
        final = fit(dev)
        blob = pickle.dumps(final)
        (out / f"h6_model_h{h}.pkl").write_bytes(blob)
        rep.update(threshold=best, model_sha256=hashlib.sha256(blob).hexdigest(),
                   final_empty_features=final.h6_empty_features_)  # fmt: skip
    except H5FailedError as exc:  # F-628: a failed fit fails this hold only
        rep["folds"] = folds
        rep["failed"] = str(exc)
    return rep


def data_hashes(data_dir: Path) -> dict[str, str]:
    out = {}
    for sym in SYMBOLS:
        with reading(str(_path(data_dir, sym))):
            out[sym] = _sha(_path(data_dir, sym))
    return out


def develop(data_dir: Path, out: Path, report: dict[str, Any]) -> None:
    check_inputs(data_dir)
    report["data_sha256"] = data_hashes(data_dir)
    sessions = sessions_between(START, D_END)
    bars, facts = load(data_dir, sessions)
    report["inputs"] = facts
    ev = h6.events(bars, sessions)
    report["events"] = len(ev)
    report["holds"] = {str(h): develop_hold(ev, sessions, h, out) for h in h6.HOLDS}
    alive = [h for h, r in report["holds"].items() if "failed" not in r]
    report["verdict"] = (f"holds {', '.join(alive)} passed the development rule; freeze before V"
                         if alive else "FAILED in development: every hold failed")  # fmt: skip


# ------------------------------------------------------------------ freeze and test


def freeze(develop_dir: Path) -> dict[str, Any]:
    if _git("status", "--porcelain", "--", *ENGINE_PATHS).stdout.strip():
        raise H6FailedError("engine files have uncommitted changes")
    dev_path = develop_dir / "h6_develop.json"
    with reading(str(dev_path)):
        dev = json.loads(dev_path.read_text(encoding="utf-8"))
    holds = {}
    for h, r in dev["holds"].items():
        if "failed" in r:
            holds[h] = {"failed": r["failed"]}
            continue
        with reading(str(develop_dir)):
            sha = _sha(develop_dir / f"h6_model_h{h}.pkl")
        if sha != r["model_sha256"]:
            raise H6FailedError(f"hold {h}: model file differs from the development report")
        holds[h] = {"model_sha256": sha, "threshold": r["threshold"]}
    if all("failed" in v for v in holds.values()):
        raise H6FailedError("every hold failed in development; nothing to freeze")
    return {"spec_sha256": _sha(SPEC), "engine_commit": _git("rev-parse", "HEAD").stdout.strip(),
            "uv_lock_sha256": _sha(LOCK), "features": list(h6.FEATURES),
            "validation_report_sha256": _sha(VALIDATION), "data_sha256": dev["data_sha256"],
            "develop_report_sha256": _sha(dev_path), "holds": holds}  # fmt: skip


def check_holds(holds: Any, dev: dict[str, Any] | None = None) -> None:
    """F-694: exactly holds 1/3/5, each a failure or a hash and a grid threshold, one alive,
    and (when given) the same as the development report."""
    if not isinstance(holds, dict) or set(holds) != {str(h) for h in h6.HOLDS}:
        raise H6FailedError("freeze must list exactly holds 1, 3 and 5")
    for h, r in holds.items():
        failed = isinstance(r, dict) and set(r) == {"failed"} and isinstance(r["failed"], str)
        alive = (isinstance(r, dict) and set(r) == {"model_sha256", "threshold"}
                 and isinstance(r["model_sha256"], str) and len(r["model_sha256"]) == 64
                 and r["threshold"] in THRESHOLDS)  # fmt: skip
        if not (failed or alive):
            raise H6FailedError(f"hold {h}: malformed freeze entry")
        if dev is not None:  # F-699: every hold, alive or failed, as in the development report
            d = dev.get("holds", {}).get(h, {})
            same = (d.get("failed") == r["failed"] if failed else
                    "failed" not in d and d.get("threshold") == r["threshold"]
                    and d.get("model_sha256") == r["model_sha256"])  # fmt: skip
            if not same:
                raise H6FailedError(f"hold {h}: freeze differs from the development report")
    if all("failed" in r for r in holds.values()):
        raise H6FailedError("no hold survived development")


def check_freeze() -> dict[str, Any]:
    committed(FREEZE)
    with reading(str(FREEZE)):
        fr = json.loads(FREEZE.read_text(encoding="utf-8"))
    keys = (
        "spec_sha256", "engine_commit", "uv_lock_sha256", "features", "validation_report_sha256",
        "data_sha256", "develop_report_sha256", "holds",
    )  # fmt: skip
    if not isinstance(fr, dict) or any(k not in fr for k in keys):
        raise H6FailedError("freeze record is malformed")
    check_holds(fr["holds"])
    bad = [name for name, ok in (
        ("spec", _sha(SPEC) == fr["spec_sha256"]), ("uv.lock", _sha(LOCK) == fr["uv_lock_sha256"]),
        ("features", fr["features"] == list(h6.FEATURES)),
        ("validation report", _sha(VALIDATION) == fr["validation_report_sha256"]),
    ) if not ok]  # fmt: skip
    if bad:
        raise H6FailedError(f"freeze does not match: {', '.join(bad)}")
    if _git("diff", "--quiet", str(fr["engine_commit"]), "--", *ENGINE_PATHS).returncode != 0:
        raise H6FailedError("engine code differs from the frozen engine commit")
    return fr


def block_lower_bound(acc: pd.DataFrame, sessions: list[date]) -> float:
    """F-622: moving blocks of 10 sessions; the 100*0.10/3 percentile of the pooled mean."""
    by_day = acc.groupby("session")["R"].agg(["sum", "count"])
    sums = np.array([by_day["sum"].get(s, 0.0) for s in sessions])
    cnts = np.array([by_day["count"].get(s, 0) for s in sessions])
    n = len(sessions)
    rng = np.random.default_rng(SEED)
    k = math.ceil(n / BLOCK)
    stats = np.empty(DRAWS)
    for i in range(DRAWS):
        starts = rng.integers(0, n - BLOCK + 1, k)
        idx = (starts[:, None] + np.arange(BLOCK)[None, :]).ravel()[:n]
        c = cnts[idx].sum()
        stats[i] = sums[idx].sum() / c if c else 0.0
    return float(np.percentile(stats, LOWER_PCT))


def w_gates(view: pd.DataFrame, sc: np.ndarray, thr: float, sessions: list[date]) -> dict[str, Any]:
    selected = sc >= thr
    status = view["status"].to_numpy()
    acc = view[selected & (status == "ok")]
    allv = view[status == "ok"]
    mean = float(acc["R"].mean()) if len(acc) else float("nan")
    by_day = acc.groupby("session")["R"].sum().reindex(sessions, fill_value=0.0)
    top = sorted(by_day.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    rest = acc[~acc["session"].isin([d for d, _ in top])]
    miss_all = float((status != "ok").mean()) if len(view) else 1.0
    miss_sel = float((status[selected] != "ok").mean()) if selected.any() else 1.0
    bound = block_lower_bound(acc, sessions) if len(acc) else float("nan")
    gates = {
        "W1": len(acc) >= W_MIN_EVENTS,
        "W2": bool(mean > 0 and bound > 0),
        "W3": bool(len(acc)) and bool(len(allv)) and mean > float(allv["R"].mean()),
        "W4": bool(len(acc)) and float(acc["R_stress"].mean()) > 0,
        "W5": bool(len(rest)) and float(rest["R"].mean()) > 0,
        "W6": miss_all <= MAX_MISSING_SHARE and miss_sel <= MAX_MISSING_SHARE,
    }
    gates["passes"] = all(gates.values())
    return {"gates": gates, "mean_R": mean, "lower_bound": bound, "missing_share_all": miss_all,
            "missing_share_selected": miss_sel, "top5_sessions_removed": [str(d) for d, _ in top],
            "W3_baseline_mean_R": float(allv["R"].mean()) if len(allv) else None,
            "W4_stress_mean_R": float(acc["R_stress"].mean()) if len(acc) else None,
            "W5_remaining_mean_R": float(rest["R"].mean()) if len(rest) else None,
            "accepted": describe(acc), "all": describe(allv)}  # fmt: skip


def test(data_dir: Path, develop_dir: Path, report: dict[str, Any]) -> None:
    fr = check_freeze()
    dev_path = develop_dir / "h6_develop.json"
    with reading(str(dev_path)):
        if _sha(dev_path) != fr["develop_report_sha256"]:
            raise H6FailedError("development report differs from the frozen one")
        dev = json.loads(dev_path.read_text(encoding="utf-8"))
    check_holds(fr["holds"], dev)
    check_inputs(data_dir)
    if data_hashes(data_dir) != fr["data_sha256"]:
        raise H6FailedError("data files differ from the frozen hashes")
    report["freeze"] = fr
    # 1. Rebuild every surviving model from D (bars cut at D's end) and match its hash.
    d_sessions = sessions_between(START, D_END)
    d_bars, _ = load(data_dir, d_sessions, until=D_END)  # only D rows are decoded (F-697)
    d_ev = h6.events(d_bars, d_sessions)
    models = {}
    for h, spec in fr["holds"].items():
        if "failed" in spec:
            continue
        view = usable_for_development(h6.hold_view(d_ev, int(h)), d_sessions)
        m = fit(view)
        if hashlib.sha256(pickle.dumps(m)).hexdigest() != spec["model_sha256"]:
            raise H6FailedError(f"hold {h}: rebuilt model differs from the frozen hash")
        models[h] = (m, float(spec["threshold"]))
    # 2. Triggers and features over the whole sample; score every V trigger first.
    sessions = sessions_between(START, V_END)
    bars, facts = load(data_dir, sessions)
    report["inputs"] = facts
    ev = h6.events(bars, sessions, with_outcomes=False)
    ev = ev[ev["session"] >= V_START].reset_index(drop=True)
    scores = {h: score(m, ev) for h, (m, _) in models.items()}
    report["selection"] = {h: {"events": len(ev), "selected": int((sc >= models[h][1]).sum()),
                               "scores_sha256": hashlib.sha256(sc.tobytes()).hexdigest()}
                           for h, sc in scores.items()}  # fmt: skip
    # 3. Outcomes, then gates per surviving hold.
    ev = h6.attach_outcomes(bars, ev)
    v_sessions = [s for s in sessions if s >= V_START]
    report["holds"] = {}
    for h, (_, thr) in models.items():
        view = h6.hold_view(ev, int(h))
        done = (view["status"] != "incomplete").to_numpy()
        kept = view[done].reset_index(drop=True)
        res = w_gates(kept, scores[h][done], thr, v_sessions)
        res["incomplete_left_out"] = int((~done).sum())
        res["auc_v"] = auc(kept, scores[h][done])
        res["summary"] = summary(kept, scores[h][done], thr)
        res["distributions"] = distributions(kept, scores[h][done], thr)
        # F-698: W6 under the original text too, where incomplete events count as missing
        st = view["status"].to_numpy()
        sel = scores[h] >= thr
        res["W6_original_version"] = bool(
            float((st != "ok").mean()) <= MAX_MISSING_SHARE
            and (float((st[sel] != "ok").mean()) if sel.any() else 1.0) <= MAX_MISSING_SHARE
        )
        report["holds"][h] = res
    for h, spec in fr["holds"].items():
        if "failed" in spec:
            report["holds"][h] = {"not_tested_on_V": spec["failed"]}
    passed = [h for h, r in report["holds"].items() if r.get("gates", {}).get("passes")]
    report["verdict"] = f"PASSED for holds {passed}" if passed else "FAILED on V"


# ------------------------------------------------------------------ command line


def write_validation(data_dir: Path) -> str:
    sessions = sessions_between(START, V_END)
    _, facts = load(data_dir, sessions)
    lines = [
        "# H6 daily data validation", "", f"Sessions {START}..{V_END}: {len(sessions)}.", "",
        "| Symbol | Off-calendar rows | Duplicate dates | Placeholder bars | Invalid bars | "
        "Missing sessions | Fetched (UTC) | SHA-256 |",
        "|---|---|---|---|---|---|---|---|",
    ]  # fmt: skip
    for sym in SYMBOLS:
        f = facts[sym]
        lines.append(f"| {sym} | {f['off_calendar']} | {f['duplicate_dates']} | {f['placeholder']} "
                     f"| {f['invalid']} | {f['missing']} | {f['fetched_at'][:19]} | "
                     f"`{_sha(_path(data_dir, sym))}` |")  # fmt: skip
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate")
    v.add_argument("--data-dir", type=Path, required=True)
    d = sub.add_parser("develop")
    d.add_argument("--data-dir", type=Path, required=True)
    d.add_argument("--output", type=Path, required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--develop", type=Path, required=True)
    t = sub.add_parser("test")
    t.add_argument("--data-dir", type=Path, required=True)
    t.add_argument("--develop", type=Path, required=True)
    t.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    command = "python -m semiedge.research.run_h6 " + " ".join(sys.argv[1:])
    if args.cmd == "validate":
        VALIDATION.write_bytes(write_validation(args.data_dir).encode("utf-8"))
        sys.stdout.write(f"wrote {VALIDATION}; commit it before any statistic\n")
        return
    if args.cmd == "freeze":
        FREEZE.write_bytes((json.dumps(freeze(args.develop), indent=1) + "\n").encode("utf-8"))
        sys.stdout.write(f"wrote {FREEZE}; commit it before the test\n")
        return
    if args.output.exists():
        raise SystemExit("output directory exists; refusing to overwrite")
    args.output.mkdir(parents=True)
    report: dict[str, Any] = {"command": command, "spec": str(SPEC.relative_to(ROOT))}
    name = f"h6_{args.cmd}.json"
    try:
        if args.cmd == "develop":
            develop(args.data_dir, args.output, report)
        else:
            test(args.data_dir, args.develop, report)
    except H5FailedError as exc:
        report["verdict"] = f"FAILED: {exc}"
    except Exception as exc:
        report["verdict"] = f"ERROR (not a result): {type(exc).__name__}: {exc}"
        _write(args.output / name, report)
        raise
    digest = _write(args.output / name, report)
    sys.stdout.write(json.dumps({"verdict": report.get("verdict"), "report_sha256": digest}) + "\n")


if __name__ == "__main__":
    main()
