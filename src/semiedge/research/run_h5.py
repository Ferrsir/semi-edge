"""Run H5 (spec ``docs/specifications/h5_ml_filter.md``): development on D, then the V test once.

Order, each step refusing to run if the one before it is missing:

``develop --data-dir data --output <dir>``
    Events on D (2019-2022), walk-forward folds, threshold, final model, development report.
``freeze --develop <dir>``
    Writes ``docs/research/evidence/h5-freeze.json`` (engine commit, ``uv.lock`` hash, feature
    schema, D input hashes, development report hash, model hash, threshold). It is committed
    before V is fetched.
``validate-v --v-data-dir <V dir>``
    Writes ``docs/research/evidence/h5-v-validation.md`` for V's 1-minute cache (the H1 format),
    committed before the test.
``test --data-dir data --v-data-dir <V dir> --develop <dir> --output <dir>``
    Checks the committed freeze and V validation, rebuilds the frozen model from D and matches
    its hash, then scores every V trigger before any V outcome is computed, and applies V1..V6.

V's bars live in their own data directory, so block D's validated cache (H1) never changes; D's
bars seed V's history. Needs the ``research`` dependency group (scikit-learn, pinned). Nothing
here trades.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import pickle
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.schema import Adjustment, DataFeed
from semiedge.research import h5
from semiedge.research.minute_validation import load_minute_frames, to_markdown, validate
from semiedge.research.run_stage_a import VALIDATION as _D_VALIDATION

D_START, D_END = date(2019, 1, 2), date(2022, 12, 30)
V_START, V_END = date(2023, 1, 3), date(2024, 11, 12)
SEED = 20261130
THRESHOLDS = (0.50, 0.55, 0.60, 0.65)
MIN_ACCEPTED_D = 300
MIN_TRAIN = 1000
FOLDS = (((2019,), 2020), ((2019, 2020), 2021), ((2019, 2020, 2021), 2022))
DRAWS = 10_000
V_MIN_EVENTS = 100
MAX_MISSING_SHARE = 0.05
SYMBOLS = (*h5.STOCKS, "SMH", "QQQ")
ROOT = Path(__file__).resolve().parents[3]  # the repository, whatever the working directory
FREEZE = ROOT / "docs/research/evidence/h5-freeze.json"
V_VALIDATION = ROOT / "docs/research/evidence/h5-v-validation.md"
D_VALIDATION = ROOT / _D_VALIDATION
LOCK = ROOT / "uv.lock"
SPEC = ROOT / "docs/specifications/h5_ml_filter.md"
# Code whose behaviour the V test depends on; it must equal the frozen engine commit (F-567).
ENGINE_PATHS = (
    "src/semiedge/research/h5.py", "src/semiedge/research/run_h5.py",
    "src/semiedge/research/minute_validation.py", "src/semiedge/research/run_stage_a.py",
    "src/semiedge/data", "pyproject.toml", "uv.lock",
)  # fmt: skip


class H5FailedError(RuntimeError):
    """A rule of the spec ends H5 (as opposed to a programming error)."""


@contextlib.contextmanager
def reading(what: str) -> Any:
    """Input boundary (F-601, F-602): a missing, unreadable or malformed input file (OSError,
    or ValueError such as bad JSON or invalid Parquet) is a FAILED input, reported as such.
    Errors anywhere else are defects and reach the ERROR handler."""
    try:
        yield
    except (OSError, ValueError) as exc:
        raise H5FailedError(f"input error reading {what}: {type(exc).__name__}: {exc}") from exc


# ------------------------------------------------------------------ provenance


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git")
    if git is None:
        raise SystemExit("git is required")
    return subprocess.run(  # noqa: S603 - fixed git argv, repository paths only
        [git, "-C", str(ROOT), *args], capture_output=True, text=True, check=False
    )


def committed(path: Path) -> None:
    """The file must be tracked by git and unmodified against HEAD."""
    if _git("ls-files", "--error-unmatch", str(path)).returncode != 0:
        raise H5FailedError(f"{path} is not committed")
    if _git("diff", "--quiet", "HEAD", "--", str(path)).returncode != 0:
        raise H5FailedError(f"{path} has uncommitted changes")


def report_hashes(path: Path) -> dict[str, str]:
    """``symbol -> first 16 hex of SHA-256`` from a committed validation report."""
    committed(path)
    pattern = r"^\| ([A-Z]+) \|.*`([0-9a-f]{16})` \|\s*$"
    with reading(str(path)):
        return dict(re.findall(pattern, path.read_text("utf-8"), re.M))


def check_cache(data_dir: Path, expected: dict[str, str], start: date, end: date) -> None:
    """Every input matches its validated hash and holds bars of ``start..end`` only."""
    base = data_dir / "raw" / "bars" / "1min" / "feed=sip" / "adjustment=split"
    lo = pd.Timestamp(start.isoformat(), tz="America/New_York")
    hi = pd.Timestamp(end.isoformat(), tz="America/New_York") + pd.Timedelta(days=1)
    for sym in SYMBOLS:
        path = base / f"{sym}.parquet"
        with reading(str(path)):
            digest = _sha(path) if path.exists() else ""
            index = pd.DatetimeIndex(pd.read_parquet(path, columns=[]).index if digest else [])
        if expected.get(sym) != digest[:16] or not digest:
            raise H5FailedError(f"{sym}: input in {data_dir} differs from its validated file")
        if len(index) == 0 or index.min() < lo or index.max() >= hi:
            raise H5FailedError(f"{sym}: the cache in {data_dir} holds bars outside its block")


# ------------------------------------------------------------------ model


def model() -> Any:
    from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: PLC0415

    return HistGradientBoostingClassifier(
        loss="log_loss", learning_rate=0.05, max_iter=200, max_leaf_nodes=15, max_depth=None,
        min_samples_leaf=200, l2_regularization=1.0, max_features=1.0, max_bins=255,
        categorical_features=None, monotonic_cst=None, interaction_cst=None, warm_start=False,
        early_stopping=False, class_weight=None, random_state=SEED,
    )  # fmt: skip


def fit(train: pd.DataFrame) -> Any:
    ok = train[train["status"] == "ok"]
    if len(ok) < MIN_TRAIN or ok["y"].nunique() < 2:
        raise H5FailedError(
            f"training set has {len(ok)} labeled events and {ok['y'].nunique()} class(es)"
        )
    x = ok[list(h5.FEATURES)].to_numpy(dtype="float64", copy=True)
    empty = ~np.isfinite(x).any(axis=0)
    # Spec change log 2026-11-30 (after feature coverage, before any outcome statistic): a
    # feature with no finite value in a training set is passed as the constant 0 for that fit.
    # A constant offers no split, so this equals leaving it out; prediction inputs are unchanged.
    x[:, empty] = 0.0
    m = model()
    m.fit(x, ok["y"].to_numpy())
    m.h5_empty_features_ = [f for f, e in zip(h5.FEATURES, empty, strict=True) if e]
    return m


def score(m: Any, ev: pd.DataFrame) -> np.ndarray:
    if ev.empty:
        return np.empty(0)
    out: np.ndarray = m.predict_proba(ev[list(h5.FEATURES)].to_numpy(dtype="float64"))[:, 1]
    return out


def auc(ev: pd.DataFrame, scores: np.ndarray) -> float | None:
    from sklearn.metrics import roc_auc_score  # noqa: PLC0415

    ok = (ev["status"] == "ok").to_numpy()
    y = ev["y"].to_numpy()[ok]
    if len(set(y)) < 2:
        return None
    return float(roc_auc_score(y, scores[ok]))


def importance(m: Any, test: pd.DataFrame) -> dict[str, float] | None:
    from sklearn.inspection import permutation_importance  # noqa: PLC0415

    ok = test[test["status"] == "ok"]
    if ok["y"].nunique() < 2:
        return None
    r = permutation_importance(m, ok[list(h5.FEATURES)].to_numpy(dtype="float64"),
                               ok["y"].to_numpy(), scoring="roc_auc", n_repeats=10,
                               random_state=SEED)  # fmt: skip
    return {f: float(v) for f, v in zip(h5.FEATURES, r.importances_mean, strict=True)}


# ------------------------------------------------------------------ events and summaries


def input_provenance(data_dirs: list[Path]) -> dict[str, Any]:
    """Full SHA-256 and fetch time of every input file, per cache directory."""
    out: dict[str, Any] = {}
    for i, data_dir in enumerate(data_dirs):
        with reading(str(data_dir)):
            loaded = load_minute_frames(data_dir, SYMBOLS, feed=DataFeed.SIP,
                                        adjustment=Adjustment.SPLIT)  # fmt: skip
        out[f"cache_{i}"] = {s: {"sha256": v[1], "fetched_at": v[2]} for s, v in loaded.items()}
    return out


def load_events(
    data_dirs: list[Path], start: date, end: date, *, with_outcomes: bool = True
) -> tuple[pd.DataFrame, dict[str, h5.Cube]]:
    """Events over ``start..end`` from the caches (D first, then V), concatenated per symbol."""
    cal = TradingCalendar("XNYS")
    sessions = cal.sessions_in_range(start, end)
    frames: dict[str, list[pd.DataFrame]] = {s: [] for s in SYMBOLS}
    for data_dir in data_dirs:
        with reading(str(data_dir)):
            loaded = load_minute_frames(data_dir, SYMBOLS, feed=DataFeed.SIP,
                                        adjustment=Adjustment.SPLIT)  # fmt: skip
        missing = [s for s in SYMBOLS if s not in loaded]
        if missing:
            raise H5FailedError(f"no 1-minute cache for {missing} in {data_dir}")
        for s in SYMBOLS:
            frames[s].append(loaded[s][0])
    lo, hi = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1)
    cubes = {}
    for s in SYMBOLS:
        f = pd.concat(frames[s]).sort_index()
        if f.index.has_duplicates:
            raise H5FailedError(f"{s}: the caches overlap")
        cubes[s] = h5.cube(f[(f.index >= lo) & (f.index < hi)], sessions, cal)
    return h5.events(cubes, with_outcomes=with_outcomes), cubes


def counts(ev: pd.DataFrame) -> dict[str, int]:
    return {str(k): int(v) for k, v in ev["status"].value_counts().items()}


def describe(x: pd.DataFrame) -> dict[str, Any]:
    if not len(x):
        return {"n": 0}
    return {"n": len(x), "mean": float(x["R"].mean()), "median": float(x["R"].median()),
            "win_rate": float((x["R"] > 0).mean()), "mean_stress": float(x["R_stress"].mean()),
            "median_stress": float(x["R_stress"].median()),
            "win_rate_stress": float((x["R_stress"] > 0).mean())}  # fmt: skip


def with_keys(ev: pd.DataFrame, sc: np.ndarray, threshold: float) -> pd.DataFrame:
    return ev.assign(
        score=sc, selected=sc >= threshold,
        year_of=pd.to_datetime(ev["session"]).dt.year,
        hour=[9 + (30 + 5 * (k + 1)) // 60 for k in ev["bin"]],
    )  # fmt: skip


def distributions(ev: pd.DataFrame) -> dict[str, Any]:
    """Overall, by year, by stock and by trigger hour (ET): accepted and all scorable events."""
    ok = ev[ev["status"] == "ok"]
    out: dict[str, Any] = {"overall": {"accepted": describe(ok[ok["selected"]]),
                                       "all": describe(ok)}}  # fmt: skip
    for key in ("year_of", "symbol", "hour"):
        out[key] = {str(k): {"accepted": describe(g[g["selected"]]), "all": describe(g)}
                    for k, g in ok.groupby(key)}  # fmt: skip
    return out


def summary(ev: pd.DataFrame, scores: np.ndarray, threshold: float) -> dict[str, Any]:
    selected = scores >= threshold
    status = ev["status"].to_numpy()
    acc = ev[selected & (status == "ok")]
    return {
        "events": len(ev),
        "selected": int(selected.sum()),
        "accepted": len(acc),
        "unfillable": int((status == "unfillable").sum()),
        "unscorable": int((status == "unscorable").sum()),
        "selected_unfillable": int((selected & (status == "unfillable")).sum()),
        "selected_unscorable": int((selected & (status == "unscorable")).sum()),
        "mean_R": float(acc["R"].mean()) if len(acc) else None,
        "mean_R_stress": float(acc["R_stress"].mean()) if len(acc) else None,
    }


def choose_threshold(pooled: dict[float, dict[str, Any]]) -> float | None:
    """Highest pooled mean R among thresholds with >= 300 accepted events; ties go lower.

    None (H5 fails in development) unless that mean is above 0.
    """
    enough = [t for t in THRESHOLDS if pooled[t]["accepted"] >= MIN_ACCEPTED_D]
    if not enough:
        return None
    best = max(enough, key=lambda t: (pooled[t]["mean_R"], -t))
    return best if pooled[best]["mean_R"] > 0 else None


# ------------------------------------------------------------------ development


def develop(data_dir: Path, out: Path, report: dict[str, Any]) -> None:
    """Fills ``report`` as it goes, so a failure keeps everything computed before it (F-564)."""
    check_cache(data_dir, report_hashes(D_VALIDATION), D_START, D_END)
    report["inputs"] = input_provenance([data_dir])
    report["d_validation_report"] = {
        "path": str(D_VALIDATION.relative_to(ROOT)),
        "sha256": _sha(D_VALIDATION),
    }
    ev, _ = load_events([data_dir], D_START, D_END)
    ev["year"] = pd.to_datetime(ev["session"]).dt.year
    report["status_counts"] = counts(ev)
    report["folds"] = []
    oof_parts, oof_scores = [], []
    m22 = test22 = None
    for train_years, test_year in FOLDS:
        m = fit(ev[ev["year"].isin(train_years)])
        test = ev[ev["year"] == test_year].reset_index(drop=True)
        sc = score(m, test)
        report["folds"].append({
            "train": list(train_years), "test": test_year, "auc": auc(test, sc),
            "empty_features_in_training": m.h5_empty_features_,
            "status_counts": counts(test),
            "by_threshold": {f"{t:.2f}": summary(test, sc, t) for t in THRESHOLDS},
        })  # fmt: skip
        oof_parts.append(test)
        oof_scores.append(sc)
        m22, test22 = m, test
    oof, oof_sc = pd.concat(oof_parts, ignore_index=True), np.concatenate(oof_scores)
    pooled = {t: summary(oof, oof_sc, t) for t in THRESHOLDS}
    report["pooled_by_threshold"] = {f"{t:.2f}": v for t, v in pooled.items()}
    report["pooled_distributions"] = {f"{t:.2f}": distributions(with_keys(oof, oof_sc, t))
                                      for t in THRESHOLDS}  # fmt: skip
    if test22 is None:
        raise H5FailedError("no development fold ran")
    report["permutation_importance_2022"] = importance(m22, test22)
    best = choose_threshold(pooled)
    if best is None:
        report["verdict"] = (
            "FAILED in development: no threshold has 300 accepted events with mean R > 0"
        )
        return
    final = fit(ev)
    report["final_empty_features"] = final.h5_empty_features_
    blob = pickle.dumps(final)
    (out / "h5_model.pkl").write_bytes(blob)
    report["threshold"] = best
    report["model_sha256"] = hashlib.sha256(blob).hexdigest()
    report["verdict"] = "development passed the threshold rule; freeze before V"


def freeze(develop_dir: Path) -> dict[str, Any]:
    """The freeze record (F-526, F-561): written, then committed before V is fetched."""
    if _git("status", "--porcelain", "--", *ENGINE_PATHS).stdout.strip():
        raise H5FailedError("engine files have uncommitted changes")
    dev_path = develop_dir / "h5_develop.json"
    with reading(str(dev_path)):
        dev = json.loads(dev_path.read_text(encoding="utf-8"))
    if "threshold" not in dev:
        raise H5FailedError("development did not pass; nothing to freeze")
    model_path = develop_dir / "h5_model.pkl"
    with reading(str(model_path)):
        model_sha = _sha(model_path)
    if model_sha != dev.get("model_sha256"):
        raise H5FailedError("model file differs from the development report")
    return {
        "spec": str(SPEC.relative_to(ROOT)), "spec_sha256": _sha(SPEC),
        "engine_commit": _git("rev-parse", "HEAD").stdout.strip(),
        "uv_lock_sha256": _sha(LOCK), "features": list(h5.FEATURES),
        "d_validation_report_sha256": _sha(D_VALIDATION),
        "develop_report_sha256": _sha(dev_path), "model_sha256": dev["model_sha256"],
        "threshold": dev["threshold"],
    }  # fmt: skip


# ------------------------------------------------------------------ the V test


def check_freeze() -> dict[str, Any]:
    """F-561: the committed freeze must match the files in use, before V is opened."""
    committed(FREEZE)
    with reading(str(FREEZE)):
        fr = json.loads(FREEZE.read_text(encoding="utf-8"))
    schema = {"spec_sha256": str, "uv_lock_sha256": str, "features": list, "engine_commit": str,
              "d_validation_report_sha256": str, "develop_report_sha256": str,
              "model_sha256": str, "threshold": float}  # fmt: skip
    if not isinstance(fr, dict) or any(not isinstance(fr.get(k), t) for k, t in schema.items()):
        raise H5FailedError("freeze record is malformed (F-572)")
    checks = {
        "spec": _sha(SPEC) == fr["spec_sha256"],
        "uv.lock": _sha(LOCK) == fr["uv_lock_sha256"],
        "features": fr["features"] == list(h5.FEATURES),
        "D validation report": _sha(D_VALIDATION) == fr["d_validation_report_sha256"],
        "threshold": float(fr["threshold"]) in THRESHOLDS,
    }
    bad = [k for k, ok in checks.items() if not ok]
    if bad:
        raise H5FailedError(f"freeze does not match: {', '.join(bad)}")
    same = _git("diff", "--quiet", str(fr["engine_commit"]), "--", *ENGINE_PATHS)
    if same.returncode != 0:
        raise H5FailedError("engine code differs from the frozen engine commit")
    return fr


def test_v(data_dir: Path, v_dir: Path, develop_dir: Path, report: dict[str, Any]) -> None:
    fr = check_freeze()
    dev_path = develop_dir / "h5_develop.json"
    with reading(str(dev_path)):
        dev_sha = _sha(dev_path)
    if dev_sha != fr["develop_report_sha256"]:
        raise H5FailedError("development report differs from the frozen one")
    report["freeze"] = {"path": str(FREEZE.relative_to(ROOT)), "sha256": _sha(FREEZE), **fr}
    thr = float(fr["threshold"])
    # 1. Rebuild the frozen model from D alone, before any V file is opened.
    check_cache(data_dir, report_hashes(D_VALIDATION), D_START, D_END)
    d_ev, _ = load_events([data_dir], D_START, D_END)
    m = fit(d_ev)
    if hashlib.sha256(pickle.dumps(m)).hexdigest() != fr["model_sha256"]:
        raise H5FailedError("the rebuilt model differs from the frozen model hash")
    # 2. V's cache must match its committed validation report (F-562).
    check_cache(v_dir, report_hashes(V_VALIDATION), V_START, V_END)
    report["inputs"] = input_provenance([data_dir, v_dir])
    report["v_validation_report"] = {
        "path": str(V_VALIDATION.relative_to(ROOT)),
        "sha256": _sha(V_VALIDATION),
    }
    # 3. Every V trigger is scored before any V outcome exists (F-563).
    ev, cubes = load_events([data_dir, v_dir], D_START, V_END, with_outcomes=False)
    ev = ev[(ev["session"] >= V_START) & (ev["session"] <= V_END)].reset_index(drop=True)
    sc = score(m, ev)
    report["selection"] = {"events": len(ev), "selected": int((sc >= thr).sum()),
                           "scores_sha256": hashlib.sha256(sc.tobytes()).hexdigest()}  # fmt: skip
    # 4. Outcomes, gates and reporting.
    ev = h5.attach_outcomes(cubes, ev)
    sessions = TradingCalendar("XNYS").sessions_in_range(V_START, V_END)
    report.update(v_gates(ev, sc, thr, sessions))
    report["summary"] = summary(ev, sc, thr)
    report["auc_v"] = auc(ev, sc)
    report["distributions"] = distributions(with_keys(ev, sc, thr))
    report["verdict"] = "PASSED all V gates" if report["gates"]["passes"] else "FAILED on V"


def lower_bound(acc: pd.DataFrame, sessions: list[date]) -> float:
    """One-sided 90% bound: 10th percentile of the pooled mean over session resamples."""
    by_day = acc.groupby("session")["R"].agg(["sum", "count"])
    sums = np.array([by_day["sum"].get(s, 0.0) for s in sessions])
    cnts = np.array([by_day["count"].get(s, 0) for s in sessions])
    rng = np.random.default_rng(SEED)
    n = len(sessions)
    stats = np.empty(DRAWS)
    for i in range(DRAWS):
        pick = rng.integers(0, n, n)
        c = cnts[pick].sum()
        stats[i] = sums[pick].sum() / c if c else 0.0
    return float(np.percentile(stats, 10))


def v_gates(ev: pd.DataFrame, sc: np.ndarray, thr: float, sessions: list[date]) -> dict[str, Any]:
    """Gates V1..V6 of the spec on scored V events (all R at the decision cost unless named)."""
    selected = sc >= thr
    status = ev["status"].to_numpy()
    acc = ev[selected & (status == "ok")]
    allv = ev[status == "ok"]
    mean = float(acc["R"].mean()) if len(acc) else float("nan")
    # V5 ranks every V session, zero-event sessions included (F-566)
    by_day = acc.groupby("session")["R"].sum().reindex(sessions, fill_value=0.0)
    top = sorted(by_day.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    rest = acc[~acc["session"].isin([d for d, _ in top])]
    missing_all = float((status != "ok").mean()) if len(ev) else 1.0
    missing_sel = float((status[selected] != "ok").mean()) if selected.any() else 1.0
    bound = lower_bound(acc, sessions) if len(acc) else float("nan")
    gates = {
        "V1": len(acc) >= V_MIN_EVENTS,
        "V2": bool(mean > 0 and bound > 0),
        "V3": bool(len(acc)) and bool(len(allv)) and mean > float(allv["R"].mean()),
        "V4": bool(len(acc)) and float(acc["R_stress"].mean()) > 0,
        "V5": bool(len(rest)) and float(rest["R"].mean()) > 0,
        "V6": missing_all <= MAX_MISSING_SHARE and missing_sel <= MAX_MISSING_SHARE,
    }
    gates["passes"] = all(gates.values())
    return {
        "gates": gates, "mean_R": mean, "bootstrap_lower_bound": bound,
        "missing_share_all": missing_all, "missing_share_selected": missing_sel,
        "top5_sessions_removed": [str(d) for d, _ in top],
        "mean_R_without_top5": float(rest["R"].mean()) if len(rest) else None,
    }  # fmt: skip


# ------------------------------------------------------------------ command line


def _write(path: Path, report: dict[str, Any]) -> str:
    """Write exact bytes (no newline translation) and return the file's SHA-256 (F-570)."""
    data = json.dumps(report, indent=1, default=str).encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("develop")
    d.add_argument("--data-dir", type=Path, required=True)
    d.add_argument("--output", type=Path, required=True)
    f = sub.add_parser("freeze")
    f.add_argument("--develop", type=Path, required=True)
    v = sub.add_parser("validate-v")
    v.add_argument("--v-data-dir", type=Path, required=True)
    t = sub.add_parser("test")
    t.add_argument("--data-dir", type=Path, required=True)
    t.add_argument("--v-data-dir", type=Path, required=True)
    t.add_argument("--develop", type=Path, required=True)
    t.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    command = "python -m semiedge.research.run_h5 " + " ".join(sys.argv[1:])
    if args.cmd == "freeze":
        FREEZE.write_text(json.dumps(freeze(args.develop), indent=1) + "\n", encoding="utf-8")
        sys.stdout.write(f"wrote {FREEZE}; commit it before fetching V\n")
        return
    if args.cmd == "validate-v":
        check_freeze()  # no V bar is read before the freeze is committed and matches (F-568)
        cal = TradingCalendar("XNYS")
        loaded = load_minute_frames(args.v_data_dir, SYMBOLS, feed=DataFeed.SIP,
                                    adjustment=Adjustment.SPLIT)  # fmt: skip
        reports = validate(loaded, SYMBOLS, start=V_START, end=V_END, calendar=cal)
        V_VALIDATION.write_text(to_markdown(reports, start=V_START, end=V_END, command=command),
                                encoding="utf-8")  # fmt: skip
        sys.stdout.write(f"wrote {V_VALIDATION}; commit it before the test\n")
        return
    if args.output.exists():
        raise SystemExit("output directory exists; refusing to overwrite")
    args.output.mkdir(parents=True)
    report: dict[str, Any] = {"command": command, "spec": str(SPEC.relative_to(ROOT))}
    name = "h5_develop.json" if args.cmd == "develop" else "h5_test.json"
    try:
        if args.cmd == "develop":
            develop(args.data_dir, args.output, report)
        else:
            test_v(args.data_dir, args.v_data_dir, args.develop, report)
    except H5FailedError as exc:
        report["verdict"] = f"FAILED: {exc}"
    except Exception as exc:
        # Anything else is a defect, not a result: record it and stop.
        report["verdict"] = f"ERROR (not a result): {type(exc).__name__}: {exc}"
        _write(args.output / name, report)
        raise
    digest = _write(args.output / name, report)
    brief = {k: v for k, v in report.items() if k in ("verdict", "threshold", "gates")}
    sys.stdout.write(json.dumps({**brief, "report_sha256": digest}, default=str) + "\n")


if __name__ == "__main__":
    main()
