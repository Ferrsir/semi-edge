"""Run H6b (spec ``docs/specifications/h6b_ml_ranking.md``).

``develop --data-dir data/h6 --output <dir>``
    Per hold: walk-forward on D (bars decoded to 2022-12-30 only), top-3 daily selection,
    development gate, final model.
``freeze --develop <dir>``
    Writes ``docs/research/evidence/h6b-freeze.json``; committed before the test.
``test --data-dir data/h6 --develop <dir> --output <dir>``
    Verifies the committed freeze and engine identity, rebuilds every surviving model from D only,
    scores every V stock-day before any V outcome, then applies X1..X6 per hold.

Data, validation, features, outcomes, model and guards are H6's (``h6``, ``run_h6``). Nothing
here trades.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import sys
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from semiedge.research import h6
from semiedge.research.run_h5 import (
    ROOT,
    H5FailedError,
    _git,
    _sha,
    _write,
    auc,
    committed,
    describe,
    reading,
)
from semiedge.research.run_h6 import (
    D_END,
    FOLDS,
    MAX_MISSING_SHARE,
    START,
    V_END,
    V_START,
    VALIDATION,
    block_lower_bound,
    check_inputs,
    data_hashes,
    fit,
    fold_train,
    importance,
    load,
    score,
    sessions_between,
    usable_for_development,
)

TOP = 3
X_MIN_ACCEPTED = 300
SPEC = ROOT / "docs/specifications/h6b_ml_ranking.md"
FREEZE = ROOT / "docs/research/evidence/h6b-freeze.json"
LOCK = ROOT / "uv.lock"
ENGINE_PATHS = (
    "src/semiedge/research/h6.py", "src/semiedge/research/run_h6.py",
    "src/semiedge/research/run_h6b.py", "src/semiedge/research/run_h5.py",
    "src/semiedge/research/h5.py", "src/semiedge/data", "pyproject.toml", "uv.lock",
)  # fmt: skip
NOT_OK = ("unfillable", "unscorable_stock", "unscorable_benchmark")


class H6bFailedError(H5FailedError):
    """A rule of the H6b spec ends a hold or the test."""


def select_top(view: pd.DataFrame, sc: np.ndarray, k: int = TOP) -> np.ndarray:
    """Per session, the ``k`` highest scores (ties: higher score, then symbol ascending)."""
    if view.empty:
        return np.zeros(0, dtype=bool)
    order = pd.DataFrame({
        "session": view["session"].to_numpy(), "neg": -sc,
        "symbol": view["symbol"].to_numpy(), "pos": np.arange(len(view)),
    })  # fmt: skip
    order = order.sort_values(["session", "neg", "symbol"], kind="mergesort")
    chosen = order.groupby("session", sort=False).head(k)["pos"].to_numpy()
    mask = np.zeros(len(view), dtype=bool)
    mask[chosen] = True
    return mask


def selection_summary(view: pd.DataFrame, selected: np.ndarray) -> dict[str, Any]:
    status = view["status"].to_numpy()
    ok = status == "ok"
    acc, allv = view[selected & ok], view[ok]
    out: dict[str, Any] = {"eligible": len(view), "selected": int(selected.sum()),
                           "accepted": len(acc)}  # fmt: skip
    for st in NOT_OK:
        out[st] = int((status == st).sum())
        out[f"selected_{st}"] = int((selected & (status == st)).sum())
    out["accepted_R"] = describe(acc)
    out["all_ok_R"] = describe(allv)
    return out


def distributions(view: pd.DataFrame, selected: np.ndarray) -> dict[str, Any]:
    v = view.assign(selected=selected, year=pd.to_datetime(view["session"]).dt.year,
                    weekday=[d.weekday() for d in view["session"]])  # fmt: skip
    ok = v[v["status"] == "ok"]
    out: dict[str, Any] = {"overall": {"accepted": describe(ok[ok["selected"]]),
                                       "all": describe(ok)}}  # fmt: skip
    for key in ("year", "symbol", "weekday"):
        out[key] = {str(k): {"accepted": describe(g[g["selected"]]), "all": describe(g)}
                    for k, g in ok.groupby(key)}  # fmt: skip
    return out


def development_gate(view: pd.DataFrame, selected: np.ndarray) -> bool:
    """Accepted mean R above 0 and above the mean of all ok eligible stock-days."""
    ok = (view["status"] == "ok").to_numpy()
    acc, allv = view[selected & ok], view[ok]
    if not len(acc) or not len(allv):
        return False
    return bool(acc["R"].mean() > 0 and acc["R"].mean() > allv["R"].mean())


def develop_hold(ev: pd.DataFrame, sessions: list[date], h: int, out: Path) -> dict[str, Any]:
    view = h6.hold_view(ev, h)
    rep: dict[str, Any] = {"status_counts": {str(k): int(v) for k, v in
                                             view["status"].value_counts().items()}}  # fmt: skip
    dev = usable_for_development(view, sessions)
    rep["left_out_exit_after_D"] = len(view) - len(dev)
    year = pd.to_datetime(dev["session"]).dt.year
    folds, parts, sels = [], [], []
    try:
        for years, test in FOLDS:
            m = fit(fold_train(dev, sessions, years, test))
            tst = dev[year == test].reset_index(drop=True)
            sc = score(m, tst)
            sel = select_top(tst, sc)
            folds.append({"train": list(years), "test": test, "auc": auc(tst, sc),
                          "empty_features_in_training": m.h6_empty_features_,
                          **selection_summary(tst, sel)})  # fmt: skip
            parts.append(tst)
            sels.append(sel)
            m_last, t_last = m, tst
        rep["folds"] = folds
        oof, oof_sel = pd.concat(parts, ignore_index=True), np.concatenate(sels)
        rep["pooled"] = selection_summary(oof, oof_sel)
        rep["pooled_distributions"] = distributions(oof, oof_sel)
        rep["permutation_importance_2022"] = importance(m_last, t_last)
        if not development_gate(oof, oof_sel):
            rep["failed"] = "accepted mean R not above 0 and above all ok stock-days"
            return rep
        final = fit(dev)
        blob = pickle.dumps(final)
        (out / f"h6b_model_h{h}.pkl").write_bytes(blob)
        rep.update(model_sha256=hashlib.sha256(blob).hexdigest(),
                   final_empty_features=final.h6_empty_features_)  # fmt: skip
    except H5FailedError as exc:
        rep["folds"] = folds
        rep["failed"] = str(exc)
    return rep


def develop(data_dir: Path, out: Path, report: dict[str, Any]) -> None:
    if _git("status", "--porcelain", "--", *ENGINE_PATHS).stdout.strip():
        raise H6bFailedError("engine files have uncommitted changes")
    report["engine_commit"] = _git("rev-parse", "HEAD").stdout.strip()  # F-801
    check_inputs(data_dir)
    report["data_sha256"] = data_hashes(data_dir)
    sessions = sessions_between(START, D_END)
    bars, facts = load(data_dir, sessions, until=D_END)
    report["inputs"] = facts
    ev = h6.events(bars, sessions, every_stock_day=True)
    report["stock_days"] = len(ev)
    report["holds"] = {str(h): develop_hold(ev, sessions, h, out) for h in h6.HOLDS}
    alive = [h for h, r in report["holds"].items() if "failed" not in r]
    report["verdict"] = (f"holds {', '.join(alive)} passed the development gate; freeze before V"
                         if alive else "FAILED in development: every hold failed")  # fmt: skip


def check_holds(holds: Any, dev: dict[str, Any] | None = None) -> None:
    if not isinstance(holds, dict) or set(holds) != {str(h) for h in h6.HOLDS}:
        raise H6bFailedError("freeze must list exactly holds 1, 3 and 5")
    for h, r in holds.items():
        failed = isinstance(r, dict) and set(r) == {"failed"} and isinstance(r["failed"], str)
        alive = (
            isinstance(r, dict) and set(r) == {"model_sha256"}
            and isinstance(r["model_sha256"], str) and len(r["model_sha256"]) == 64
        )  # fmt: skip
        if not (failed or alive):
            raise H6bFailedError(f"hold {h}: malformed freeze entry")
        if dev is not None:
            d = dev.get("holds", {}).get(h, {})
            if failed:
                same = d.get("failed") == r["failed"]
            else:
                same = "failed" not in d and d.get("model_sha256") == r["model_sha256"]
            if not same:
                raise H6bFailedError(f"hold {h}: freeze differs from the development report")
    if all("failed" in r for r in holds.values()):
        raise H6bFailedError("no hold survived development")


def freeze(develop_dir: Path) -> dict[str, Any]:
    if _git("status", "--porcelain", "--", *ENGINE_PATHS).stdout.strip():
        raise H6bFailedError("engine files have uncommitted changes")
    dev_path = develop_dir / "h6b_develop.json"
    with reading(str(dev_path)):
        dev = json.loads(dev_path.read_text(encoding="utf-8"))
    holds: dict[str, Any] = {}
    for h, r in dev["holds"].items():
        if "failed" in r:
            holds[h] = {"failed": r["failed"]}
            continue
        with reading(str(develop_dir)):
            sha = _sha(develop_dir / f"h6b_model_h{h}.pkl")
        if sha != r["model_sha256"]:
            raise H6bFailedError(f"hold {h}: model file differs from the development report")
        holds[h] = {"model_sha256": sha}
    check_holds(holds, dev)
    head = _git("rev-parse", "HEAD").stdout.strip()
    if dev.get("engine_commit") != head:  # F-801: freeze only what this engine developed
        raise H6bFailedError("development was produced by a different engine commit")
    return {"spec_sha256": _sha(SPEC), "engine_commit": head,
            "uv_lock_sha256": _sha(LOCK), "features": list(h6.FEATURES),
            "validation_report_sha256": _sha(VALIDATION), "data_sha256": dev["data_sha256"],
            "develop_report_sha256": _sha(dev_path), "holds": holds}  # fmt: skip


def check_freeze() -> dict[str, Any]:
    committed(FREEZE)
    with reading(str(FREEZE)):
        fr = json.loads(FREEZE.read_text(encoding="utf-8"))
    keys = (
        "spec_sha256", "engine_commit", "uv_lock_sha256", "features", "validation_report_sha256",
        "data_sha256", "develop_report_sha256", "holds",
    )  # fmt: skip
    if not isinstance(fr, dict) or any(k not in fr for k in keys):
        raise H6bFailedError("freeze record is malformed")
    check_holds(fr["holds"])
    bad = [n for n, ok in (
        ("spec", _sha(SPEC) == fr["spec_sha256"]), ("uv.lock", _sha(LOCK) == fr["uv_lock_sha256"]),
        ("features", fr["features"] == list(h6.FEATURES)),
        ("validation report", _sha(VALIDATION) == fr["validation_report_sha256"]),
    ) if not ok]  # fmt: skip
    if bad:
        raise H6bFailedError(f"freeze does not match: {', '.join(bad)}")
    if _git("diff", "--quiet", str(fr["engine_commit"]), "--", *ENGINE_PATHS).returncode != 0:
        raise H6bFailedError("engine code differs from the frozen engine commit")
    return fr


def x_gates(view: pd.DataFrame, selected: np.ndarray, sessions: list[date]) -> dict[str, Any]:
    status = view["status"].to_numpy()
    ok = status == "ok"
    acc, allv = view[selected & ok], view[ok]
    mean = float(acc["R"].mean()) if len(acc) else float("nan")
    by_day = acc.groupby("session")["R"].sum().reindex(sessions, fill_value=0.0)
    top = sorted(by_day.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    rest = acc[~acc["session"].isin([d for d, _ in top])]
    miss_all = float((~ok).mean()) if len(view) else 1.0
    miss_sel = float((~ok[selected]).mean()) if selected.any() else 1.0
    bound = block_lower_bound(acc, sessions) if len(acc) else float("nan")
    gates = {
        "X1": len(acc) >= X_MIN_ACCEPTED,
        "X2": bool(mean > 0 and bound > 0),
        "X3": bool(len(acc)) and bool(len(allv)) and mean > float(allv["R"].mean()),
        "X4": bool(len(acc)) and float(acc["R_stress"].mean()) > 0,
        "X5": bool(len(rest)) and float(rest["R"].mean()) > 0,
        "X6": miss_all <= MAX_MISSING_SHARE and miss_sel <= MAX_MISSING_SHARE,
    }
    gates["passes"] = all(gates.values())
    return {"gates": gates, "mean_R": mean, "lower_bound": bound, "missing_share_all": miss_all,
            "missing_share_selected": miss_sel, "top5_sessions_removed": [str(d) for d, _ in top],
            "X3_baseline_mean_R": float(allv["R"].mean()) if len(allv) else None,
            "X4_stress_mean_R": float(acc["R_stress"].mean()) if len(acc) else None,
            "X5_remaining_mean_R": float(rest["R"].mean()) if len(rest) else None}  # fmt: skip


def test(data_dir: Path, develop_dir: Path, report: dict[str, Any]) -> None:
    fr = check_freeze()
    dev_path = develop_dir / "h6b_develop.json"
    with reading(str(dev_path)):
        if _sha(dev_path) != fr["develop_report_sha256"]:
            raise H6bFailedError("development report differs from the frozen one")
        dev = json.loads(dev_path.read_text(encoding="utf-8"))
    check_holds(fr["holds"], dev)
    check_inputs(data_dir)
    if data_hashes(data_dir) != fr["data_sha256"]:
        raise H6bFailedError("data files differ from the frozen hashes")
    report["freeze"] = fr
    d_sessions = sessions_between(START, D_END)
    d_bars, _ = load(data_dir, d_sessions, until=D_END)
    d_ev = h6.events(d_bars, d_sessions, every_stock_day=True)
    models = {}
    for h, spec in fr["holds"].items():
        if "failed" in spec:
            continue
        m = fit(usable_for_development(h6.hold_view(d_ev, int(h)), d_sessions))
        if hashlib.sha256(pickle.dumps(m)).hexdigest() != spec["model_sha256"]:
            raise H6bFailedError(f"hold {h}: rebuilt model differs from the frozen hash")
        models[h] = m
    sessions = sessions_between(START, V_END)
    bars, facts = load(data_dir, sessions)
    report["inputs"] = facts
    ev = h6.events(bars, sessions, with_outcomes=False, every_stock_day=True)
    ev = ev[ev["session"] >= V_START].reset_index(drop=True)
    scores = {h: score(m, ev) for h, m in models.items()}
    sel = {h: select_top(ev, sc) for h, sc in scores.items()}
    report["selection"] = {h: {"eligible": len(ev), "selected": int(s.sum()),
                               "scores_sha256": hashlib.sha256(scores[h].tobytes()).hexdigest()}
                           for h, s in sel.items()}  # fmt: skip
    ev = h6.attach_outcomes(bars, ev, holds=tuple(int(h) for h in models))  # F-802
    v_sessions = [s for s in sessions if s >= V_START]
    report["holds"] = {}
    for h in models:
        view = h6.hold_view(ev, int(h))
        done = (view["status"] != "incomplete").to_numpy()
        kept = view[done].reset_index(drop=True)
        res = x_gates(kept, sel[h][done], v_sessions)
        res["incomplete_left_out"] = int((~done).sum())
        res["auc_v"] = auc(kept, scores[h][done])
        res["summary"] = selection_summary(kept, sel[h][done])
        res["distributions"] = distributions(kept, sel[h][done])
        accepted = sel[h][done] & (kept["status"] == "ok").to_numpy()
        res["distinct_stocks_accepted"] = int(kept.loc[accepted, "symbol"].nunique())  # F-803
        res["distinct_stocks_selected"] = int(kept.loc[sel[h][done], "symbol"].nunique())
        st = view["status"].to_numpy()
        res["X6_alternative"] = bool(
            float((st != "ok").mean()) <= MAX_MISSING_SHARE
            and (float((st[sel[h]] != "ok").mean()) if sel[h].any() else 1.0) <= MAX_MISSING_SHARE
        )
        report["holds"][h] = res
    for h, spec in fr["holds"].items():
        if "failed" in spec:
            report["holds"][h] = {"not_tested_on_V": spec["failed"]}
    passed = [h for h, r in report["holds"].items() if r.get("gates", {}).get("passes")]
    report["verdict"] = f"PASSED for holds {passed}" if passed else "FAILED on V"


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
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
    command = "python -m semiedge.research.run_h6b " + " ".join(sys.argv[1:])
    if args.cmd == "freeze":
        FREEZE.write_bytes((json.dumps(freeze(args.develop), indent=1) + "\n").encode("utf-8"))
        sys.stdout.write(f"wrote {FREEZE}; commit it before the test\n")
        return
    if args.output.exists():
        raise SystemExit("output directory exists; refusing to overwrite")
    args.output.mkdir(parents=True)
    report: dict[str, Any] = {"command": command, "spec": str(SPEC.relative_to(ROOT))}
    name = f"h6b_{args.cmd}.json"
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
