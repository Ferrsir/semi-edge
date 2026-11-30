"""Run ``xtrend_v1`` (spec ``docs/specifications/xtrend_v1.md``, #196).

``python -m semiedge.research.run_xtrend --data-dir data --output <dir> [--validate-only]``

Validation runs first and stops the run on any failure: coverage of every session for all 11
symbols, placeholder bars, finite positive prices, and the GLD/TLT dividend-adjustment check.
``--validate-only`` writes the manifest and the validation facts and computes no statistic.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from semiedge.backtest import xtrend as xt
from semiedge.data.calendar import TradingCalendar
from semiedge.data.schema import Adjustment, DataFeed, DataSource
from semiedge.data.store import ParquetBarStore

SEED = 20261130
BLOCK = 6
RESAMPLES = 10_000
Z_95 = 1.6448536269514722
PROFILES = {"5k": (0.25, 0.75), "default": (0.05, 0.20)}


INPUTS: tuple[tuple[Adjustment, tuple[str, ...]], ...] = (
    (Adjustment.ALL, xt.UNIVERSE),
    (Adjustment.SPLIT, ("GLD", "TLT")),
)


def _series(store: Any, sym: str, adj: Adjustment) -> Any:
    """Stored bars, which must be Alpaca SIP bars with the requested adjustment (F-476)."""
    series = store.read(sym, feed=DataFeed.SIP, adjustment=adj)
    if series is None:
        raise xt.XtrendDataError(f"{sym}: no cached {adj.value} bars")
    if (
        series.source != DataSource.ALPACA
        or series.feed != DataFeed.SIP
        or series.adjustment != adj
    ):
        raise xt.XtrendDataError(f"{sym}: bars are not Alpaca SIP {adj.value} bars")
    return series


def _load(store: Any, symbols: tuple[str, ...], adj: Adjustment) -> dict[str, Any]:
    return {sym: _series(store, sym, adj).frame for sym in symbols}


def manifest(data_dir: Path) -> dict[str, Any]:
    """Hash and provenance of every input file (F-477)."""
    store = ParquetBarStore(data_dir)
    rows = {}
    for adj, syms in INPUTS:
        for sym in syms:
            series = _series(store, sym, adj)
            path = data_dir / "raw" / "bars" / "daily" / "feed=sip" / f"adjustment={adj.value}"
            f = path / f"{sym}.parquet"
            frame = series.frame
            rows[f"{adj.value}/{sym}"] = {
                "symbol": sym,
                "source": series.source.value,
                "feed": series.feed.value,
                "adjustment": series.adjustment.value,
                "fetched_at": series.fetched_at.isoformat(),
                "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
                "rows": len(frame),
                "first": str(pd.DatetimeIndex(frame.index).min().date()),
                "last": str(pd.DatetimeIndex(frame.index).max().date()),
            }
    return rows


def validate(data_dir: Path) -> tuple[xt.Panel, dict[str, Any]]:
    store = ParquetBarStore(data_dir)
    cal = TradingCalendar("XNYS")
    frames = _load(store, xt.UNIVERSE, Adjustment.ALL)
    panel, counts = xt.build_panel(frames, cal, start=xt.START, end=xt.END)
    split = _load(store, ("GLD", "TLT"), Adjustment.SPLIT)
    split_panel_frames = {s: split[s] for s in ("GLD", "TLT")}
    idx = panel.closes.index
    split_closes = {}
    for s, f in split_panel_frames.items():
        g = f.copy()
        g.index = pd.DatetimeIndex(pd.DatetimeIndex(g.index).date)
        split_closes[s] = g["close"].reindex(idx)
    facts = xt.check_dividend_adjustment({s: panel.closes[s] for s in ("GLD", "TLT")}, split_closes)
    return panel, {"sessions": len(panel.sessions), "rows_by_symbol": counts, **facts}


def _excess(equity: pd.Series, cash: pd.Series) -> np.ndarray:
    return (xt.monthly_returns(equity) - xt.monthly_returns(cash)).to_numpy()


def sharpe_diff_interval(a: np.ndarray, b: np.ndarray) -> list[float]:
    """Moving-block bootstrap (block 6, 10,000 resamples, seed fixed) of SR(a) - SR(b)."""
    rng = np.random.default_rng(SEED)
    n = len(a)
    starts = n - BLOCK + 1
    diffs = np.empty(RESAMPLES)
    for k in range(RESAMPLES):
        picks = rng.integers(0, starts, size=math.ceil(n / BLOCK))
        idx = (picks[:, None] + np.arange(BLOCK)[None, :]).ravel()[:n]
        x, y = a[idx], b[idx]
        diffs[k] = (x.mean() / x.std(ddof=1) - y.mean() / y.std(ddof=1)) * math.sqrt(12)
    return [float(np.percentile(diffs, 5)), float(np.percentile(diffs, 95))]


def min_track_record_months(x: np.ndarray) -> float:
    """Bailey and Lopez de Prado: months needed for SR > 0 at 95% (non-annualised SR)."""
    sr = x.mean() / x.std(ddof=1)
    if sr <= 0:
        return float("inf")
    z = (x - x.mean()) / x.std(ddof=0)
    skew, kurt = float((z**3).mean()), float((z**4).mean())
    return float(1 + (1 - skew * sr + (kurt - 1) / 4 * sr**2) * (Z_95 / sr) ** 2)


def summary(equity: pd.Series, cash: pd.Series) -> dict[str, float]:
    return {
        "cagr": xt.cagr(equity),
        "sharpe_excess": xt.sharpe_excess(equity, cash),
        "max_drawdown": xt.max_drawdown(equity),
        "cagr_without_3_best": xt.cagr_without_best(equity),
    }


def run(panel: xt.Panel) -> dict[str, Any]:
    first = xt.FIRST_DECISION
    rules = {"xtrend": xt.decide, "B1": xt.B1, "B3": xt.B3, "cash": xt.CASH_RULE}
    eq: dict[str, dict[float, pd.Series]] = {}
    for cost in (xt.DECISION_COST_BPS, xt.STRESS_COST_BPS):
        for name, rule in rules.items():
            eq.setdefault(name, {})[cost] = xt.simulate(panel, rule, cost_bps=cost,
                                                        first_decision=first)  # fmt: skip
        eq.setdefault("B2", {})[cost] = xt.simulate(
            panel, xt.B2, cost_bps=cost, first_decision=first, rebalance=False
        )
    d, s = xt.DECISION_COST_BPS, xt.STRESS_COST_BPS
    gate = xt.gates(
        strategy=eq["xtrend"][d], b1=eq["B1"][d], b2=eq["B2"][d], cash=eq["cash"][d],
        strategy_stress=eq["xtrend"][s], b1_stress=eq["B1"][s], b2_stress=eq["B2"][s],
        cash_stress=eq["cash"][s],
    )  # fmt: skip
    months = len(xt.monthly_returns(eq["xtrend"][d]))
    holdings: dict[str, int] = {}
    for i in xt.month_end_positions(panel.sessions):
        if panel.sessions[i] >= first:
            for sym in xt.decide(panel.closes.iloc[: i + 1]):
                holdings[sym] = holdings.get(sym, 0) + 1
    trades: list[tuple[Any, float]] = []
    xt.simulate(panel, xt.decide, cost_bps=d, first_decision=first, trades=trades)
    years = months / 12
    me = xt.month_end_equity(eq["xtrend"][d])
    yearly = me.groupby(pd.DatetimeIndex(me.index).year).last()
    prev = pd.concat([pd.Series([1.0]), yearly.iloc[:-1]]).to_numpy()
    annual = {int(str(y)): float(v / p - 1) for (y, v), p in zip(yearly.items(), prev, strict=True)}
    strat_x, b1_x = _excess(eq["xtrend"][d], eq["cash"][d]), _excess(eq["B1"][d], eq["cash"][d])
    accounts = {}
    for prof, (pos, gross) in PROFILES.items():

        def sizing(w: dict[str, float], p: float = pos, g: float = gross) -> dict[str, float]:
            return xt.account_weights(w, max_position=p, max_gross=g)

        acct = xt.simulate(panel, xt.decide, cost_bps=d, first_decision=first, sizing=sizing)
        accounts[prof] = {"cagr": xt.cagr(acct), "max_drawdown": xt.max_drawdown(acct)}
    return {
        "spec": "docs/specifications/xtrend_v1.md",
        "months": months,
        "first_trade": str(eq["xtrend"][d].index[0].date()),
        "last_close": str(eq["xtrend"][d].index[-1].date()),
        "gates": gate,
        "decision_cost": {k: summary(v[d], eq["cash"][d]) for k, v in eq.items()},
        "stress_cost": {k: summary(v[s], eq["cash"][s]) for k, v in eq.items()},
        "annual_returns": annual,
        "months_held": holdings,
        "turnover": {
            "convention": "notional bought plus sold at each execution open over the portfolio "
            "value at that open, summed over all executions (initial purchase included), per year",
            "per_year": math.fsum(x for _, x in trades) / years,
            "initial_purchase": trades[0][1],
            "executions": len(trades),
        },
        "sharpe_diff_vs_B1_90pct": sharpe_diff_interval(strat_x, b1_x),
        "min_track_record_months": min_track_record_months(strat_x),
        "months_available": months,
        "account_view": accounts,
        "limitations": [
            f"{months} monthly observations cannot distinguish a small Sharpe advantage from zero.",
            "The bootstrap interval for the Sharpe difference with B1 is descriptive, not a gate.",
            "MinTRL is the number of months needed for the observed Sharpe to exceed 0 at 95% "
            "confidence; compare it with the months available above.",
            "Development evidence only: the history of these asset classes is public knowledge. "
            "Confirmation is the forward SIM ledger in the spec.",
        ],
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--validate-only", action="store_true")
    args = p.parse_args()
    if args.output.exists():
        raise SystemExit("output directory exists; refusing to overwrite")
    files = manifest(args.data_dir)
    panel, facts = validate(args.data_dir)
    args.output.mkdir(parents=True)
    (args.output / "manifest.json").write_text(json.dumps(files, indent=1), encoding="utf-8")
    (args.output / "validation.json").write_text(json.dumps(facts, indent=1), encoding="utf-8")
    sys.stdout.write(json.dumps(facts, indent=1) + "\n")
    if args.validate_only:
        return
    report = run(panel)
    (args.output / "xtrend_v1.json").write_text(json.dumps(report, indent=1, default=float),
                                                encoding="utf-8")  # fmt: skip
    sys.stdout.write(json.dumps(report["gates"], default=str) + "\n")


if __name__ == "__main__":
    main()
