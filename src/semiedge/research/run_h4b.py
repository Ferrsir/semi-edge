"""Run H4b (spec ``docs/specifications/h4b_ml_dip.md``): development on D, then the V test once.

Order, each step refusing to run if the one before it is missing:

``develop --data-dir data --output <dir>``
    Events on D, walk-forward folds with the next-session label boundary, pooled out-of-fold AUC
    (D1), threshold (D2), final model, development report.
``freeze --develop <dir>``
    Writes ``docs/research/evidence/h4b-freeze.json``; committed before V is fetched.
``validate-v --v-data-dir <V dir>``
    Writes ``docs/research/evidence/h4b-v-validation.md`` for V's own 1-minute cache.
``test --data-dir data --v-data-dir <V dir> --develop <dir> --output <dir>``
    Checks the freeze and V validation, rebuilds the frozen model from D and matches its hash,
    scores every V trigger before any V outcome exists, and applies Y1..Y6.

The model, its settings, scoring, AUC, importance, cache checks and provenance are H5's
(``run_h5``), as the spec inherits them. Needs the ``research`` dependency group. Nothing here
trades.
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
from semiedge.data.schema import Adjustment, DataFeed
from semiedge.research import h4b, h5
from semiedge.research.minute_validation import load_minute_frames, to_markdown, validate
from semiedge.research.run_h5 import (
    D_END,
    D_START,
    D_VALIDATION,
    DRAWS,
    FOLDS,
    LOCK,
    MAX_MISSING_SHARE,
    ROOT,
    SEED,
    SYMBOLS,
    THRESHOLDS,
    V_END,
    V_MIN_EVENTS,
    V_START,
    _git,
    _sha,
    _write,
    auc,
    check_cache,
    choose_threshold,
    committed,
    describe,
    distributions,
    fit,
    importance,
    input_provenance,
    reading,
    report_hashes,
    score,
    with_keys,
)
from semiedge.research.run_h5 import H5FailedError as RuleFailedError

MIN_AUC = 0.55  # D1, the owner's target
BLOCK = 5  # Y2 block length, in sessions
LOWER_PCT = 10  # Y2: the 10th percentile, linear interpolation
FREEZE = ROOT / "docs/research/evidence/h4b-freeze.json"
V_VALIDATION = ROOT / "docs/research/evidence/h4b-v-validation.md"
SPEC = ROOT / "docs/specifications/h4b_ml_dip.md"
ENGINE_PATHS = (
    "src/semiedge/research/h4b.py", "src/semiedge/research/run_h4b.py",
    "src/semiedge/research/h5.py", "src/semiedge/research/run_h5.py",
    "src/semiedge/research/minute_validation.py", "src/semiedge/research/run_stage_a.py",
    "src/semiedge/data", "pyproject.toml", "uv.lock",
)  # fmt: skip
DEVELOP_JSON, MODEL_PKL, TEST_JSON = "h4b_develop.json", "h4b_model.pkl", "h4b_test.json"


# ------------------------------------------------------------------ events and summaries


def load_events(
    data_dirs: list[Path], start: date, end: date, *, with_outcomes: bool = True
) -> tuple[pd.DataFrame, dict[str, h5.Cube]]:
    """H4b events over ``start..end`` from the caches (D first, then V), per symbol."""
    cal = TradingCalendar("XNYS")
    sessions = cal.sessions_in_range(start, end)
    frames: dict[str, list[pd.DataFrame]] = {s: [] for s in SYMBOLS}
    for data_dir in data_dirs:
        with reading(str(data_dir)):
            loaded = load_minute_frames(data_dir, SYMBOLS, feed=DataFeed.SIP,
                                        adjustment=Adjustment.SPLIT)  # fmt: skip
        missing = [s for s in SYMBOLS if s not in loaded]
        if missing:
            raise RuleFailedError(f"no 1-minute cache for {missing} in {data_dir}")
        for s in SYMBOLS:
            frames[s].append(loaded[s][0])
    lo, hi = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1)
    cubes = {}
    for s in SYMBOLS:
        f = pd.concat(frames[s]).sort_index()
        if f.index.has_duplicates:
            raise RuleFailedError(f"{s}: the caches overlap")
        cubes[s] = h5.cube(f[(f.index >= lo) & (f.index < hi)], sessions, cal)
    return h4b.events(cubes, with_outcomes=with_outcomes), cubes


def counts(ev: pd.DataFrame) -> dict[str, int]:
    return {s: int((ev["status"] == s).sum()) for s in h4b.STATUSES}


def summary(ev: pd.DataFrame, scores: np.ndarray, threshold: float) -> dict[str, Any]:
    """Counts and means; incomplete events are counted and left out of every share."""
    selected = scores >= threshold
    status = ev["status"].to_numpy()
    acc = ev[selected & (status == "ok")]
    return {
        "events": len(ev),
        "incomplete": int((status == "incomplete").sum()),
        "selected": int(selected.sum()),
        "accepted": len(acc),
        "unfillable": int((status == "unfillable").sum()),
        "unscorable": int((status == "unscorable").sum()),
        "selected_incomplete": int((selected & (status == "incomplete")).sum()),
        "selected_unfillable": int((selected & (status == "unfillable")).sum()),
        "selected_unscorable": int((selected & (status == "unscorable")).sum()),
        "mean_R": float(acc["R"].mean()) if len(acc) else None,
        "mean_R_stress": float(acc["R_stress"].mean()) if len(acc) else None,
    }


def training_set(ev: pd.DataFrame, test_year: int) -> tuple[pd.DataFrame, int]:
    """Training events of years before ``test_year`` whose exit session is before that year.

    Returns the usable events and how many were left out by the label boundary.
    """
    earlier = ev[ev["year"] < test_year]
    first_day = date(test_year, 1, 1)
    usable = np.array([x is not None and x < first_day for x in earlier["exit_session"]],
                      dtype=bool)  # fmt: skip
    return earlier[usable], int((~usable).sum())


# ------------------------------------------------------------------ development


def develop(data_dir: Path, out: Path, report: dict[str, Any]) -> None:
    """Fills ``report`` as it goes, so a failure keeps everything computed before it."""
    check_cache(data_dir, report_hashes(D_VALIDATION), D_START, D_END)
    report["inputs"] = input_provenance([data_dir])
    report["d_validation_report"] = {
        "path": str(D_VALIDATION.relative_to(ROOT)),
        "sha256": _sha(D_VALIDATION),
    }
    ev, _ = load_events([data_dir], D_START, D_END)
    ev["year"] = pd.to_datetime(ev["session"]).dt.year
    report["status_counts"] = counts(ev)
    report["label_unavailable_in_d"] = int((ev["status"] == "incomplete").sum())
    report["folds"] = []
    oof_parts, oof_scores = [], []
    m22 = test22 = None
    for train_years, test_year in FOLDS:
        train, left_out = training_set(ev, test_year)
        if sorted(set(train["year"])) != sorted(train_years):
            raise RuleFailedError(f"fold {test_year}: training years {sorted(set(train['year']))}")
        m = fit(train)
        test = ev[ev["year"] == test_year].reset_index(drop=True)
        sc = score(m, test)
        report["folds"].append({
            "train": list(train_years), "test": test_year, "auc": auc(test, sc),
            "train_left_out_by_label_boundary": left_out,
            "empty_features_in_training": m.h5_empty_features_,
            "status_counts": counts(test),
            "by_threshold": {f"{t:.2f}": summary(test, sc, t) for t in THRESHOLDS},
        })  # fmt: skip
        oof_parts.append(test)
        oof_scores.append(sc)
        m22, test22 = m, test
    oof, oof_sc = pd.concat(oof_parts, ignore_index=True), np.concatenate(oof_scores)
    pooled_auc = auc(oof, oof_sc)
    report["pooled_oof_auc"] = pooled_auc
    pooled = {t: summary(oof, oof_sc, t) for t in THRESHOLDS}
    report["pooled_by_threshold"] = {f"{t:.2f}": v for t, v in pooled.items()}
    report["pooled_distributions"] = {f"{t:.2f}": distributions(with_keys(oof, oof_sc, t))
                                      for t in THRESHOLDS}  # fmt: skip
    if test22 is None:
        raise RuleFailedError("no development fold ran")
    report["permutation_importance_2022"] = importance(m22, test22)
    best = choose_threshold(pooled)
    d1 = pooled_auc is not None and pooled_auc >= MIN_AUC
    d2 = best is not None
    report["development_gates"] = {"D1_auc_at_least_0.55": d1, "D2_threshold_mean_R_above_0": d2}
    if not (d1 and d2):
        failed = [g for g, ok in (("D1", d1), ("D2", d2)) if not ok]
        report["verdict"] = f"FAILED in development: {' and '.join(failed)} not met"
        return
    final = fit(ev)  # status "ok" only, so every label ends on or before D's last session
    report["final_empty_features"] = final.h5_empty_features_
    blob = pickle.dumps(final)
    (out / MODEL_PKL).write_bytes(blob)
    report["threshold"] = best
    report["model_sha256"] = hashlib.sha256(blob).hexdigest()
    report["verdict"] = "development passed D1 and D2; freeze before V"


def freeze(develop_dir: Path) -> dict[str, Any]:
    """The freeze record: written, then committed before V is fetched."""
    if _git("status", "--porcelain", "--", *ENGINE_PATHS).stdout.strip():
        raise RuleFailedError("engine files have uncommitted changes")
    dev_path = develop_dir / DEVELOP_JSON
    with reading(str(dev_path)):
        dev = json.loads(dev_path.read_text(encoding="utf-8"))
    if "threshold" not in dev:
        raise RuleFailedError("development did not pass; nothing to freeze")
    model_path = develop_dir / MODEL_PKL
    with reading(str(model_path)):
        model_sha = _sha(model_path)
    if model_sha != dev.get("model_sha256"):
        raise RuleFailedError("model file differs from the development report")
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
    """The committed freeze must match the files in use, before V is opened."""
    committed(FREEZE)
    with reading(str(FREEZE)):
        fr = json.loads(FREEZE.read_text(encoding="utf-8"))
    schema = {"spec_sha256": str, "uv_lock_sha256": str, "features": list, "engine_commit": str,
              "d_validation_report_sha256": str, "develop_report_sha256": str,
              "model_sha256": str, "threshold": float}  # fmt: skip
    if not isinstance(fr, dict) or any(not isinstance(fr.get(k), t) for k, t in schema.items()):
        raise RuleFailedError("freeze record is malformed")
    checks = {
        "spec": _sha(SPEC) == fr["spec_sha256"],
        "uv.lock": _sha(LOCK) == fr["uv_lock_sha256"],
        "features": fr["features"] == list(h5.FEATURES),
        "D validation report": _sha(D_VALIDATION) == fr["d_validation_report_sha256"],
        "threshold": float(fr["threshold"]) in THRESHOLDS,
    }
    bad = [k for k, ok in checks.items() if not ok]
    if bad:
        raise RuleFailedError(f"freeze does not match: {', '.join(bad)}")
    same = _git("diff", "--quiet", str(fr["engine_commit"]), "--", *ENGINE_PATHS)
    if same.returncode != 0:
        raise RuleFailedError("engine code differs from the frozen engine commit")
    return fr


def test_v(data_dir: Path, v_dir: Path, develop_dir: Path, report: dict[str, Any]) -> None:
    fr = check_freeze()
    dev_path = develop_dir / DEVELOP_JSON
    with reading(str(dev_path)):
        dev_sha = _sha(dev_path)
    if dev_sha != fr["develop_report_sha256"]:
        raise RuleFailedError("development report differs from the frozen one")
    report["freeze"] = {"path": str(FREEZE.relative_to(ROOT)), "sha256": _sha(FREEZE), **fr}
    thr = float(fr["threshold"])
    # 1. Rebuild the frozen model from D alone, before any V file is opened.
    check_cache(data_dir, report_hashes(D_VALIDATION), D_START, D_END)
    d_ev, _ = load_events([data_dir], D_START, D_END)
    m = fit(d_ev)
    if hashlib.sha256(pickle.dumps(m)).hexdigest() != fr["model_sha256"]:
        raise RuleFailedError("the rebuilt model differs from the frozen model hash")
    # 2. V's cache must match its committed validation report.
    check_cache(v_dir, report_hashes(V_VALIDATION), V_START, V_END)
    report["inputs"] = input_provenance([data_dir, v_dir])
    report["v_validation_report"] = {
        "path": str(V_VALIDATION.relative_to(ROOT)),
        "sha256": _sha(V_VALIDATION),
    }
    # 3. Every V trigger is scored before any V outcome exists.
    ev, cubes = load_events([data_dir, v_dir], D_START, V_END, with_outcomes=False)
    ev = ev[(ev["session"] >= V_START) & (ev["session"] <= V_END)].reset_index(drop=True)
    sc = score(m, ev)
    report["selection"] = {"events": len(ev), "selected": int((sc >= thr).sum()),
                           "scores_sha256": hashlib.sha256(sc.tobytes()).hexdigest()}  # fmt: skip
    # 4. Outcomes, gates and reporting.
    ev = h4b.attach_outcomes(cubes, ev)
    sessions = TradingCalendar("XNYS").sessions_in_range(V_START, V_END)
    report.update(y_gates(ev, sc, thr, sessions))
    report["summary"] = summary(ev, sc, thr)
    report["auc_v"] = auc(ev, sc)
    report["distributions"] = distributions(with_keys(ev, sc, thr))
    report["verdict"] = "PASSED all V gates" if report["gates"]["passes"] else "FAILED on V"


def block_lower_bound(acc: pd.DataFrame, sessions: list[date]) -> float:
    """Y2: moving blocks of 5 sessions; the 10th percentile of the pooled mean (linear).

    Each event counts in its trigger session (column ``session``), once per draw of it.
    """
    by_day = acc.groupby("session")["R"].agg(["sum", "count"])
    sums = np.array([by_day["sum"].get(s, 0.0) for s in sessions])
    cnts = np.array([by_day["count"].get(s, 0) for s in sessions])
    n = len(sessions)
    rng = np.random.default_rng(SEED)
    k = math.ceil(n / BLOCK)
    stats = np.empty(DRAWS)
    for i in range(DRAWS):
        starts = rng.integers(0, n - BLOCK + 1, k)  # uniform over the N - 4 possible starts
        idx = (starts[:, None] + np.arange(BLOCK)[None, :]).ravel()[:n]
        c = cnts[idx].sum()
        stats[i] = sums[idx].sum() / c if c else 0.0
    return float(np.percentile(stats, LOWER_PCT))


def y_gates(ev: pd.DataFrame, sc: np.ndarray, thr: float, sessions: list[date]) -> dict[str, Any]:
    """Gates Y1..Y6 on scored V events (R at the decision cost unless named)."""
    selected = sc >= thr
    status = ev["status"].to_numpy()
    acc = ev[selected & (status == "ok")]
    allv = ev[status == "ok"]
    mean = float(acc["R"].mean()) if len(acc) else float("nan")
    # Y5: every V session ranked by the summed accepted R of events triggered in it
    by_day = acc.groupby("session")["R"].sum().reindex(sessions, fill_value=0.0)
    top = sorted(by_day.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    rest = acc[~acc["session"].isin([d for d, _ in top])]
    # Y6: incomplete events are left out of both shares
    scored = status != "incomplete"
    bad = (status == "unfillable") | (status == "unscorable")
    missing_all = float(bad[scored].mean()) if scored.any() else 1.0
    sel_scored = selected & scored
    missing_sel = float(bad[sel_scored].mean()) if sel_scored.any() else 1.0
    bound = block_lower_bound(acc, sessions) if len(acc) else float("nan")
    gates = {
        "Y1": len(acc) >= V_MIN_EVENTS,
        "Y2": bool(mean > 0 and bound > 0),
        "Y3": bool(len(acc)) and bool(len(allv)) and mean > float(allv["R"].mean()),
        "Y4": bool(len(acc)) and float(acc["R_stress"].mean()) > 0,
        "Y5": bool(len(rest)) and float(rest["R"].mean()) > 0,
        "Y6": missing_all <= MAX_MISSING_SHARE and missing_sel <= MAX_MISSING_SHARE,
    }
    gates["passes"] = all(gates.values())
    return {
        "gates": gates, "mean_R": mean, "bootstrap_lower_bound": bound,
        "missing_share_all": missing_all, "missing_share_selected": missing_sel,
        "incomplete_left_out": int((~scored).sum()),
        "top5_sessions_removed": [str(d) for d, _ in top],
        "mean_R_without_top5": float(rest["R"].mean()) if len(rest) else None,
        "accepted": describe(acc),
    }  # fmt: skip


# ------------------------------------------------------------------ command line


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
    command = "python -m semiedge.research.run_h4b " + " ".join(sys.argv[1:])
    if args.cmd == "freeze":
        FREEZE.write_text(json.dumps(freeze(args.develop), indent=1) + "\n", encoding="utf-8")
        sys.stdout.write(f"wrote {FREEZE}; commit it before fetching V\n")
        return
    if args.cmd == "validate-v":
        check_freeze()  # no V bar is read before the freeze is committed and matches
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
    name = DEVELOP_JSON if args.cmd == "develop" else TEST_JSON
    try:
        if args.cmd == "develop":
            develop(args.data_dir, args.output, report)
        else:
            test_v(args.data_dir, args.v_data_dir, args.develop, report)
    except RuleFailedError as exc:
        report["verdict"] = f"FAILED: {exc}"
    except Exception as exc:
        report["verdict"] = f"ERROR (not a result): {type(exc).__name__}: {exc}"
        _write(args.output / name, report)
        raise
    digest = _write(args.output / name, report)
    brief = {
        k: v
        for k, v in report.items()
        if k in ("verdict", "threshold", "gates", "pooled_oof_auc", "development_gates")
    }
    sys.stdout.write(json.dumps({**brief, "report_sha256": digest}, default=str) + "\n")


if __name__ == "__main__":
    main()
