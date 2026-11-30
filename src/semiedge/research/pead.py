"""``pead_v1`` engine (spec ``docs/specifications/pead_v1.md``): reaction, signal, outcome, gates.

Pure functions on cleaned daily bars (``h6.clean``) and earnings events
(``earnings_history.events``). The signal at reaction session ``a`` reads closes of ``a - 1`` and
``a`` only; the outcome reads the open of ``a + 1`` to the close of ``a + 20``. All returns are
price returns from split-adjusted bars (no dividends). Nothing here trades.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from semiedge.research import h6
from semiedge.research.earnings_history import TEST_END, TEST_START, Event

HOLD = 20
DECISION_COST = 0.0010
STRESS_COST = 0.0020
BLOCK = 20
DRAWS = 10_000
SEED = 20261130
LOWER_PCT = 10
G1_MIN = 150
MAX_SHARE = 0.05
YEARS = (2023, 2024, 2025, 2026)
COLUMNS = ("symbol", "fiscal", "a", "surprise", "ear", "signal", "status", "r", "r_stress",
           "price_return", "price_return_stress")  # fmt: skip


def _present(b: h6.Bars, i: int) -> bool:
    return bool(np.isfinite(b.close[i]))  # h6.clean leaves a whole row NaN for a missing session


def score(
    events: Sequence[Event], bars: dict[str, h6.Bars], sessions: list[date]
) -> tuple[pd.DataFrame, int]:
    """One row per event with a defined reaction, and the number of ``no_reaction`` events.

    ``sessions`` are the calendar sessions the bars are aligned to, ending at ``TEST_END``.
    """
    if sessions[-1] != TEST_END:
        raise ValueError("bars must end at the test window's last session")
    idx = {s: i for i, s in enumerate(sessions)}
    spy = bars[h6.BENCH]
    rows: list[dict[str, Any]] = []
    no_reaction = 0
    for e in events:
        if not TEST_START <= e.a <= TEST_END:
            raise ValueError(f"{e.symbol} {e.a}: event outside the test window")
        i = idx[e.a]
        stock = bars[e.symbol]
        if i < 1 or not all(_present(b, j) for b in (stock, spy) for j in (i - 1, i)):
            no_reaction += 1
            continue
        ear = math.log(stock.close[i] / stock.close[i - 1]) - math.log(
            spy.close[i] / spy.close[i - 1]
        )
        row: dict[str, Any] = {"symbol": e.symbol, "fiscal": e.fiscal, "a": e.a,
                               "surprise": e.surprise, "ear": ear,
                               "signal": bool(e.surprise > 0 and ear > 0)}  # fmt: skip
        nan = float("nan")
        row.update(r=nan, r_stress=nan, price_return=nan, price_return_stress=nan)
        if i + HOLD >= len(sessions):
            row["status"] = "incomplete"
        elif not all(_present(b, j) for b in (stock, spy) for j in range(i + 1, i + HOLD + 1)):
            row["status"] = "unscorable"
        else:
            row["status"] = "ok"
            own = math.log(stock.close[i + HOLD] / stock.open[i + 1])
            mkt = math.log(spy.close[i + HOLD] / spy.open[i + 1])
            row.update(r=own - mkt - 2 * DECISION_COST, r_stress=own - mkt - 2 * STRESS_COST,
                       price_return=own - 2 * DECISION_COST,
                       price_return_stress=own - 2 * STRESS_COST)  # fmt: skip
        rows.append(row)
    frame = pd.DataFrame(rows, columns=list(COLUMNS))
    frame["signal"] = frame["signal"].astype(bool)
    return frame, no_reaction


def block_lower_bound(sig: pd.DataFrame, sessions: list[date]) -> float:
    """G2: moving blocks of 20 test sessions; each event in its reaction session; 10th pct."""
    by_day = sig.groupby("a")["r"].agg(["sum", "count"])
    sums = np.array([by_day["sum"].get(s, 0.0) for s in sessions])
    cnts = np.array([by_day["count"].get(s, 0) for s in sessions])
    n = len(sessions)
    rng = np.random.default_rng(SEED)
    k = math.ceil(n / BLOCK)
    stats = np.empty(DRAWS)
    for d in range(DRAWS):
        starts = rng.integers(0, n - BLOCK + 1, k)  # uniform over the N - 19 possible starts
        pick = (starts[:, None] + np.arange(BLOCK)[None, :]).ravel()[:n]
        c = cnts[pick].sum()
        stats[d] = sums[pick].sum() / c if c else 0.0
    return float(np.percentile(stats, LOWER_PCT))


def describe(x: pd.Series) -> dict[str, Any]:
    if not len(x):
        return {"n": 0}
    return {"n": len(x), "mean": float(x.mean()), "median": float(x.median()),
            "win_rate": float((x > 0).mean())}  # fmt: skip


def gates(ev: pd.DataFrame, no_reaction: int, test_sessions: list[date]) -> dict[str, Any]:
    """G1..G7 of the spec (decision cost unless named)."""
    ok = ev[(ev["status"] == "ok").to_numpy(dtype=bool)]
    sig_all = ev[ev["signal"].to_numpy(dtype=bool)]  # boolean masks even when empty (F-1111)
    sig = ok[ok["signal"].to_numpy(dtype=bool)]
    mean = float(sig["r"].mean()) if len(sig) else float("nan")
    bound = block_lower_bound(sig, test_sessions) if len(sig) else float("nan")
    by_day = sig.groupby("a")["r"].sum().reindex(test_sessions, fill_value=0.0)
    top = sorted(by_day.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    rest = sig[~sig["a"].isin([d for d, _ in top])]
    year_means = {y: float(g["r"].mean()) for y, g in sig.groupby(pd.to_datetime(sig["a"]).dt.year)}
    positive_years = sum(1 for y in YEARS if year_means.get(y, float("nan")) > 0)
    sig_scored = sig_all[sig_all["status"] != "incomplete"]
    unscorable_share = (
        float((sig_scored["status"] == "unscorable").mean()) if len(sig_scored) else 1.0
    )
    population = no_reaction + len(ev)  # timed, non-duplicate, in-window, valid surprise
    no_reaction_share = no_reaction / population if population else 1.0
    g = {
        "G1": len(sig) >= G1_MIN,
        "G2": bool(mean > 0 and bound > 0),
        "G3": bool(len(sig)) and bool(len(ok)) and mean > float(ok["r"].mean()),
        "G4": bool(len(sig)) and float(sig["r_stress"].mean()) > 0,
        "G5": bool(len(rest)) and float(rest["r"].mean()) > 0,
        "G6": positive_years >= 3,
        "G7": unscorable_share <= MAX_SHARE and no_reaction_share <= MAX_SHARE,
    }
    g["passes"] = all(g.values())
    return {
        "gates": g, "signal_ok_events": len(sig), "mean_r": mean, "bootstrap_lower_bound": bound,
        "mean_r_all_ok": float(ok["r"].mean()) if len(ok) else None,
        "mean_r_stress": float(sig["r_stress"].mean()) if len(sig) else None,
        "top5_sessions_removed": [str(d) for d, _ in top],
        "mean_r_without_top5": float(rest["r"].mean()) if len(rest) else None,
        "mean_r_by_year": {str(y): year_means.get(y) for y in YEARS},
        "positive_years": positive_years,
        "unscorable_share_of_signal": unscorable_share, "no_reaction_share": no_reaction_share,
    }  # fmt: skip


def report_tables(ev: pd.DataFrame) -> dict[str, Any]:
    """Descriptive tables (not gates): signal and all ok events, overall, by year and by symbol.

    ``r`` is market-adjusted; ``price_return`` is the stock's own price return (no dividends).
    """
    ok = ev[(ev["status"] == "ok").to_numpy(dtype=bool)]
    out: dict[str, Any] = {}
    both = ("r", "price_return")  # F-1113: both returns at every level
    for name, part in (("signal", ok[ok["signal"].to_numpy(dtype=bool)]), ("all", ok)):
        years = pd.to_datetime(part["a"]).dt.year
        out[name] = {
            "overall": {k: describe(part[k]) for k in both},
            "by_year": {str(y): {k: describe(g[k]) for k in both} for y, g in part.groupby(years)},
            "by_symbol": {s: {k: describe(g[k]) for k in both} for s, g in part.groupby("symbol")},
        }
    return out
