"""Run Stage B of the lead-lag plan on block D (both completeness versions; v2 decides).

``python -m semiedge.research.run_stage_b --data-dir data --output <new dir>``

Uses the same input gates as Stage A (committed validation report, matching hashes, block D
only). Runs the fixed family of 1,632 tests, the Romano-Wolf stepdown and the walk-forward
increment for every rejected test. Writes the full family with its test count.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.intraday import session_bar_starts
from semiedge.data.quality import placeholder_mask
from semiedge.data.schema import Adjustment, DataFeed
from semiedge.research import leadlag_stage_a as sa
from semiedge.research import leadlag_stage_b as sb
from semiedge.research.minute_validation import load_minute_frames
from semiedge.research.run_stage_a import (
    END,
    INDEXES,
    START,
    STOCKS,
    _check_inputs,
    _committed_hashes,
)

KS = (1, 5)
HS = (5, 15, 30)
FOLDS = (((2019,), 2020), ((2019, 2020), 2021), ((2019, 2020, 2021), 2022))
DECISION_SHARE = 0.95  # version 2 decides (plan change log, 2026-11-29)


def log_opens(frames: dict[str, pd.DataFrame], symbols: tuple[str, ...], sessions: list[Any],
              cal: TradingCalendar) -> dict[str, np.ndarray]:  # fmt: skip
    out: dict[str, np.ndarray] = {}
    grids = [session_bar_starts(cal, s, minutes=1) for s in sessions]
    for sym in symbols:
        arr = np.full((len(sessions), sa.MINUTES), np.nan)
        frame = frames[sym]
        usable = frame[~placeholder_mask(frame)]
        for d, grid in enumerate(grids):
            arr[d, : len(grid)] = np.log(usable["open"].reindex(grid).to_numpy(dtype=float))
        out[sym] = arr
    return out


def relations(
    panel: sa.Panel, opens: dict[str, np.ndarray], share: float
) -> Iterator[tuple[str, sb.TestInputs, dict[str, Any]]]:
    """Yield ``(name, TestInputs)`` for the 272 relations of the fixed family."""
    q = panel.returns["QQQ"]
    mpd = panel.minutes_per_day
    for a in STOCKS:
        for b in STOCKS:
            if a == b:
                continue
            f = sa.pair_factor(panel, STOCKS, a, b)
            ea, ska = sa.residuals(panel.returns[a], q, f, mpd, complete_share=share)
            eb, skb = sa.residuals(panel.returns[b], q, f, mpd, complete_share=share)
            beta_b = sa.rolling_betas(panel.returns[b], q, f, mpd, complete_share=share)
            factor_opens = np.stack([opens[s] for s in STOCKS if s not in (a, b)])
            inp = sb.TestInputs(ea, eb, q, f, opens[b], opens["QQQ"], factor_opens, beta_b, mpd)
            yield f"{a}->{b}", inp, {"leader": ska, "follower": skb}
    for b in STOCKS:
        eb, skb = sa.residuals(panel.returns[b], q, None, mpd, complete_share=share)
        beta_b = sa.rolling_betas(panel.returns[b], q, None, mpd, complete_share=share)
        sector = sa.pair_factor(panel, STOCKS, b, b, minimum=11)
        for name, series in (("SECTOR", sector), ("SMH", panel.returns["SMH"])):
            el, skl = sa.residuals(series, q, None, mpd, complete_share=share)
            inp = sb.TestInputs(el, eb, q, None, opens[b], opens["QQQ"], None, beta_b, mpd)
            yield f"{name}->{b}", inp, {"leader": skl, "follower": skb}


def run(data_dir: Path, share: float, masks_out: Path) -> dict[str, Any]:
    expected = _committed_hashes()
    _check_inputs(data_dir, (*STOCKS, *INDEXES), expected)
    cal = TradingCalendar("XNYS")
    sessions = cal.sessions_in_range(START, END)
    loaded = load_minute_frames(
        data_dir, (*STOCKS, *INDEXES), feed=DataFeed.SIP, adjustment=Adjustment.SPLIT
    )
    frames = {s: v[0] for s, v in loaded.items()}
    panel = sa.build_panel(frames, (*STOCKS, *INDEXES), sessions, cal)
    opens = log_opens(frames, (*STOCKS, "QQQ"), sessions, cal)
    draws = sa.bootstrap_days(len(sessions))
    years = np.array([s.year for s in sessions])
    tests: list[dict[str, Any]] = []
    tstars: list[np.ndarray] = []
    masks: dict[str, np.ndarray] = {}
    keep: dict[int, tuple[sb.TestInputs, int, int]] = {}
    for name, inp, skips in relations(panel, opens, share):
        for k in KS:
            for h in HS:
                stats = sb.day_stats(inp, k, h)
                res = sb.test_statistic(stats, draws)  # applies the 5% unscorable gate (F-301)
                key = f"{name}|k={k}|h={h}"
                masks[f"{key}|signal"] = np.packbits(stats.signal_mask)  # F-302: every signal
                masks[f"{key}|scorable"] = np.packbits(stats.scorable_mask)
                record = {"relation": name, "k": k, "h": h, "residual_skips": skips,
                          "signals_by_day": stats.signals_by_day.tolist(),
                          "unscorable_by_day": stats.unscorable_by_day.tolist(),
                          **{x: v for x, v in res.items() if x != "tstar"}}  # fmt: skip
                if "failed" in res:
                    tstars.append(np.full(len(draws), -np.inf))  # excluded from the max (F-311)
                    record["t"] = -np.inf
                else:
                    tstars.append(res["tstar"])
                    keep[len(tests)] = (inp, k, h)
                tests.append(record)
    np.savez_compressed(masks_out, **masks)  # type: ignore[arg-type]  # numpy stub: **kwds
    t = np.array([x["t"] for x in tests])
    rejected = sb.romano_wolf(t, np.stack(tstars, axis=1))
    passed = []
    fold_masks = [(np.isin(years, tr), years == te) for tr, te in FOLDS]
    for i, (rec, rej) in enumerate(zip(tests, rejected, strict=True)):
        rec["romano_wolf_rejected"] = bool(rej)
        if rej:  # F-313: folds only for rejected tests, an undefined fold fails the gate
            inp, k, h = keep[i]
            rec["walk_forward"] = sb.walk_forward(sb.day_stats(inp, k, h), fold_masks)
            rec["passes_stage_b"] = bool(rec["walk_forward"]["passes"])
            if rec["passes_stage_b"]:
                passed.append(f"{rec['relation']} k={rec['k']} h={rec['h']}")
    if len(tests) != 1632:  # the fixed family (plan, Stage B)
        raise SystemExit(f"expected 1,632 tests, built {len(tests)}")
    return {"block": [START.isoformat(), END.isoformat()], "complete_share": share,
            "decision_version": share == DECISION_SHARE,
            "bootstrap": {"resamples": len(draws), "seed": sa.SEED, "unit": "whole days"},
            "folds": [[*f[0], f[1]] for f in FOLDS],
            "tests": len(tests), "rejected": int(rejected.sum()), "passed_stage_b": passed,
            "family": tests}  # fmt: skip


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    # one completeness version alone (v2 decides) bounds memory use
    p.add_argument("--version", choices=("v1", "v2", "both"), default="both")
    args = p.parse_args()
    if args.output.exists():
        raise SystemExit("output directory exists; refusing to overwrite")
    args.output.mkdir(parents=True)
    for version, share in (("v1", 1.0), ("v2", DECISION_SHARE)):
        if args.version not in ("both", version):
            continue
        report = run(args.data_dir, share, args.output / f"stage_b_{version}_signal_masks.npz")
        (args.output / f"stage_b_{version}.json").write_text(
            json.dumps(report, default=float), encoding="utf-8"
        )
        sys.stdout.write(
            f"{version}: {report['tests']} tests, {report['rejected']} rejected by Romano-Wolf, "
            f"{len(report['passed_stage_b'])} pass Stage B: {report['passed_stage_b']}\n"
        )


if __name__ == "__main__":
    main()
