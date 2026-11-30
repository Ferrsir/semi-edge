"""Run H5 (spec ``docs/specifications/h5_ml_filter.md``): development on D, then the V test once.

``python -m semiedge.research.run_h5 develop --data-dir data --output <dir>``
    Events on D (2019-2022), walk-forward folds, threshold, final model, development report.
``python -m semiedge.research.run_h5 test --data-dir data --v-data-dir <V dir> --frozen <develop
dir> --output <dir>``
    Scores V (2023-01-03..2024-11-12) once with the frozen model and applies gates V1..V6. V's
    bars live in their own data directory, so block D's validated cache (H1) is never changed;
    D's bars seed V's history.

Needs the ``research`` dependency group (scikit-learn, pinned). Nothing here trades.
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

from semiedge.data.calendar import TradingCalendar
from semiedge.data.schema import Adjustment, DataFeed
from semiedge.research import h5
from semiedge.research.minute_validation import load_minute_frames
from semiedge.research.run_stage_a import _check_inputs, _committed_hashes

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


class H5FailedError(RuntimeError):
    """A rule of the spec ends H5 (as opposed to a programming error)."""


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
    m = model()
    m.fit(ok[list(h5.FEATURES)].to_numpy(dtype="float64"), ok["y"].to_numpy())
    return m


def score(m: Any, ev: pd.DataFrame) -> np.ndarray:
    out: np.ndarray = m.predict_proba(ev[list(h5.FEATURES)].to_numpy(dtype="float64"))[:, 1]
    return out


def auc(ev: pd.DataFrame, scores: np.ndarray) -> float | None:
    from sklearn.metrics import roc_auc_score  # noqa: PLC0415

    ok = (ev["status"] == "ok").to_numpy()
    y = ev["y"].to_numpy()[ok]
    if len(set(y)) < 2:
        return None
    return float(roc_auc_score(y, scores[ok]))


def summary(ev: pd.DataFrame, scores: np.ndarray, threshold: float) -> dict[str, Any]:
    selected = scores >= threshold
    ok = (ev["status"] == "ok").to_numpy()
    acc = ev[selected & ok]
    return {
        "events": len(ev),
        "selected": int(selected.sum()),
        "accepted": len(acc),
        "selected_unfillable": int((selected & (ev["status"] == "unfillable").to_numpy()).sum()),
        "selected_unscorable": int((selected & (ev["status"] == "unscorable").to_numpy()).sum()),
        "mean_R": float(acc["R"].mean()) if len(acc) else None,
        "mean_R_stress": float(acc["R_stress"].mean()) if len(acc) else None,
    }


SYMBOLS = (*h5.STOCKS, "SMH", "QQQ")


def load_events(
    data_dirs: list[Path], start: date, end: date
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Events over ``start..end`` from one or more caches (D first, then V), concatenated."""
    _check_inputs(data_dirs[0], SYMBOLS, _committed_hashes())  # block D, as validated for H1
    cal = TradingCalendar("XNYS")
    sessions = cal.sessions_in_range(start, end)
    frames: dict[str, list[pd.DataFrame]] = {s: [] for s in SYMBOLS}
    inputs: dict[str, Any] = {}
    for i, data_dir in enumerate(data_dirs):
        loaded = load_minute_frames(
            data_dir, SYMBOLS, feed=DataFeed.SIP, adjustment=Adjustment.SPLIT
        )
        missing = [s for s in SYMBOLS if s not in loaded]
        if missing:
            raise H5FailedError(f"no 1-minute cache for {missing} in {data_dir}")
        for s in SYMBOLS:
            frames[s].append(loaded[s][0])
            inputs[f"{i}/{s}"] = {"sha256": loaded[s][1], "fetched_at": loaded[s][2]}
    lo, hi = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1)
    cubes = {}
    for s in SYMBOLS:
        f = pd.concat(frames[s]).sort_index()
        if f.index.has_duplicates:
            raise H5FailedError(f"{s}: the caches overlap")
        cubes[s] = h5.cube(f[(f.index >= lo) & (f.index < hi)], sessions, cal)
    return h5.events(cubes), inputs


def counts(ev: pd.DataFrame) -> dict[str, int]:
    return {str(k): int(v) for k, v in ev["status"].value_counts().items()}


def develop(data_dir: Path, out: Path) -> dict[str, Any]:
    ev, inputs = load_events([data_dir], D_START, D_END)
    ev["year"] = pd.to_datetime(ev["session"]).dt.year
    report: dict[str, Any] = {"inputs": inputs, "status_counts": counts(ev), "folds": []}
    oof_parts, oof_scores = [], []
    models: dict[int, Any] = {}
    for train_years, test_year in FOLDS:
        m = fit(ev[ev["year"].isin(train_years)])
        test = ev[ev["year"] == test_year].reset_index(drop=True)
        sc = score(m, test)
        models[test_year] = (m, test, sc)
        report["folds"].append({
            "train": list(train_years), "test": test_year, "auc": auc(test, sc),
            "status_counts": counts(test),
            "by_threshold": {f"{t:.2f}": summary(test, sc, t) for t in THRESHOLDS},
        })  # fmt: skip
        oof_parts.append(test)
        oof_scores.append(sc)
    oof, oof_sc = pd.concat(oof_parts, ignore_index=True), np.concatenate(oof_scores)
    pooled = {t: summary(oof, oof_sc, t) for t in THRESHOLDS}
    report["pooled_by_threshold"] = {f"{t:.2f}": v for t, v in pooled.items()}
    m22, test22, _ = models[2022]
    report["permutation_importance_2022"] = importance(m22, test22)
    best = choose_threshold(pooled)
    if best is None:
        report["verdict"] = (
            "FAILED in development: no threshold has 300 accepted events with mean R > 0"
        )
        return report
    final = fit(ev)
    blob = pickle.dumps(final)
    (out / "h5_model.pkl").write_bytes(blob)
    report["threshold"] = best
    report["model_sha256"] = hashlib.sha256(blob).hexdigest()
    report["verdict"] = "development passed the threshold rule; freeze before V"
    return report


def choose_threshold(pooled: dict[float, dict[str, Any]]) -> float | None:
    """Highest pooled mean R among thresholds with >= 300 accepted events; ties go lower.

    None (H5 fails in development) unless that mean is above 0.
    """
    enough = [t for t in THRESHOLDS if pooled[t]["accepted"] >= MIN_ACCEPTED_D]
    if not enough:
        return None
    best = max(enough, key=lambda t: (pooled[t]["mean_R"], -t))
    return best if pooled[best]["mean_R"] > 0 else None


def importance(m: Any, test: pd.DataFrame) -> dict[str, float] | None:
    from sklearn.inspection import permutation_importance  # noqa: PLC0415

    ok = test[test["status"] == "ok"]
    if ok["y"].nunique() < 2:
        return None
    r = permutation_importance(m, ok[list(h5.FEATURES)].to_numpy(dtype="float64"),
                               ok["y"].to_numpy(), scoring="roc_auc", n_repeats=10,
                               random_state=SEED)  # fmt: skip
    return {f: float(v) for f, v in zip(h5.FEATURES, r.importances_mean, strict=True)}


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


def test_v(data_dir: Path, v_dir: Path, frozen: Path) -> dict[str, Any]:
    dev = json.loads((frozen / "h5_develop.json").read_text(encoding="utf-8"))
    thr = float(dev["threshold"])
    ev, inputs = load_events([data_dir, v_dir], D_START, V_END)  # D seeds V's history (spec)
    # The frozen model is rebuilt from D alone (fixed seed) and must be byte-identical to the
    # frozen file's hash; nothing is unpickled and nothing is fitted on V.
    sess = pd.to_datetime(ev["session"])
    m = fit(ev[sess <= pd.Timestamp(D_END)])
    if hashlib.sha256(pickle.dumps(m)).hexdigest() != dev["model_sha256"]:
        raise H5FailedError("the rebuilt model differs from the frozen model hash")
    ev = ev[(ev["session"] >= V_START) & (ev["session"] <= V_END)].reset_index(drop=True)
    sc = score(m, ev)
    sessions = TradingCalendar("XNYS").sessions_in_range(V_START, V_END)
    result = v_gates(ev, sc, thr, sessions)
    selected = sc >= thr
    ev = ev.assign(score=sc, selected=selected,
                   hour=[9 + (30 + 5 * (k + 1)) // 60 for k in ev["bin"]])  # fmt: skip
    acc = ev[selected & (ev["status"] == "ok").to_numpy()]
    return {
        "inputs": inputs, "threshold": thr, **result,
        "events": len(ev), "selected": int(selected.sum()), "accepted": len(acc),
        "status_counts": counts(ev), "auc_v": auc(ev, sc),
        "accepted_R": describe(acc), "all_R": describe(ev[ev["status"] == "ok"]),
        "by_year": breakdown(ev, "year_of"), "by_stock": breakdown(ev, "symbol"),
        "by_hour": breakdown(ev, "hour"),
    }  # fmt: skip


def v_gates(ev: pd.DataFrame, sc: np.ndarray, thr: float, sessions: list[date]) -> dict[str, Any]:
    """Gates V1..V6 of the spec on scored V events (all R at the decision cost unless named)."""
    selected = sc >= thr
    status = ev["status"].to_numpy()
    acc = ev[selected & (status == "ok")]
    allv = ev[status == "ok"]
    mean = float(acc["R"].mean()) if len(acc) else float("nan")
    by_day = acc.groupby("session")["R"].sum()
    top = sorted(by_day.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    rest = acc[~acc["session"].isin([d for d, _ in top])]
    missing_all = float((status != "ok").mean()) if len(ev) else 1.0
    missing_sel = float((status[selected] != "ok").mean()) if selected.any() else 1.0
    bound = lower_bound(acc, sessions) if len(acc) else float("nan")
    gates = {
        "V1": len(acc) >= V_MIN_EVENTS,
        "V2": bool(mean > 0 and bound > 0),
        "V3": bool(len(acc)) and mean > float(allv["R"].mean()),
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


def describe(x: pd.DataFrame) -> dict[str, Any]:
    if not len(x):
        return {"n": 0}
    return {"n": len(x), "mean": float(x["R"].mean()), "median": float(x["R"].median()),
            "win_rate": float((x["R"] > 0).mean()), "mean_stress": float(x["R_stress"].mean()),
            "median_stress": float(x["R_stress"].median()),
            "win_rate_stress": float((x["R_stress"] > 0).mean())}  # fmt: skip


def breakdown(ev: pd.DataFrame, key: str) -> dict[str, Any]:
    ev = ev.assign(year_of=pd.to_datetime(ev["session"]).dt.year)
    ok = ev[ev["status"] == "ok"]
    return {str(k): {"accepted": describe(g[g["selected"]]), "all": describe(g)}
            for k, g in ok.groupby(key)}  # fmt: skip


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("develop")
    d.add_argument("--data-dir", type=Path, required=True)
    d.add_argument("--output", type=Path, required=True)
    t = sub.add_parser("test")
    t.add_argument("--data-dir", type=Path, required=True)
    t.add_argument("--v-data-dir", type=Path, required=True)
    t.add_argument("--frozen", type=Path, required=True)
    t.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.output.exists():
        raise SystemExit("output directory exists; refusing to overwrite")
    args.output.mkdir(parents=True)
    try:
        if args.cmd == "develop":
            report = develop(args.data_dir, args.output)
            name = "h5_develop.json"
        else:
            report = test_v(args.data_dir, args.v_data_dir, args.frozen)
            name = "h5_test.json"
    except H5FailedError as exc:
        report, name = {"verdict": f"FAILED: {exc}"}, f"h5_{args.cmd}_failed.json"
    (args.output / name).write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    brief = {k: v for k, v in report.items() if k in ("verdict", "threshold", "gates")}
    sys.stdout.write(json.dumps(brief, default=str) + "\n")


if __name__ == "__main__":
    main()
