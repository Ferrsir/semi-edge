"""Pure, deterministic target-weight rules for `factor_etf_v1` (paper-only baseline).

Specification: `docs/specifications/factor_etf_v1.md` (PR #288).
Zero network, zero broker imports, zero parameter sweeps.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

import pandas as pd

RISKY_ETFS: tuple[str, ...] = ("QUAL", "VLUE", "MTUM")
DEFENSIVE_ETF = "SHY"
BENCHMARKS: tuple[str, ...] = ("SPY", "IEF", "SHY")
SMA_WINDOW = 200
QUARTER_END_MONTHS = frozenset({3, 6, 9, 12})

Variant = Literal["static_ew", "trend_brake_200d"]


@dataclass(frozen=True)
class AllocationDecision:
    decision_session: date
    variant: Variant
    weights: dict[str, float]
    sleeve_trend_on: dict[str, bool]
    sma_values: dict[str, float]


def quarterly_rebalance_dates(sessions: Sequence[date]) -> list[date]:
    """Return the last observed session of each complete Mar/Jun/Sep/Dec month.

    A quarter-end month is emitted only when a strictly later month exists in
    ``sessions``, preventing a partial trailing month from acting as a completed
    quarter end.
    """
    if len(sessions) != len(set(sessions)) or list(sessions) != sorted(sessions):
        raise ValueError("sessions must be strictly sorted and unique")
    rebalance: list[date] = []
    for idx, day in enumerate(sessions):
        if day.month not in QUARTER_END_MONTHS:
            continue
        if idx + 1 >= len(sessions):
            continue
        nxt = sessions[idx + 1]
        if (nxt.year, nxt.month) != (day.year, day.month):
            rebalance.append(day)
    return rebalance


def _validated_close_history(
    series: pd.Series[float],
    symbol: str,
    decision_session: date,
    min_len: int,
) -> pd.Series[float]:
    if series.empty:
        raise ValueError(f"{symbol}: close series is empty")
    if not series.index.is_unique or not series.index.is_monotonic_increasing:
        raise ValueError(f"{symbol}: close index must be strictly increasing and unique")
    index_dates = [ts.date() if isinstance(ts, pd.Timestamp) else ts for ts in series.index]
    if decision_session not in index_dates:
        raise ValueError(f"{symbol}: missing close on decision_session {decision_session}")
    cutoff = index_dates.index(decision_session) + 1
    sliced = series.iloc[:cutoff]
    if len(sliced) < min_len:
        raise ValueError(
            f"{symbol}: requires at least {min_len} completed sessions, got {len(sliced)}"
        )
    window = sliced.iloc[-min_len:]
    if any(not math.isfinite(float(v)) or float(v) <= 0.0 for v in window.to_numpy()):
        raise ValueError(f"{symbol}: non-finite or non-positive close in lookback window")
    return sliced


def target_weights(
    closes: Mapping[str, pd.Series[float]],
    decision_session: date,
    *,
    variant: Variant,
    sma_window: int = SMA_WINDOW,
) -> AllocationDecision:
    """Compute causal equal-weight ETF allocations using closes ``<= decision_session``.

    ``static_ew`` allocates ``1/3`` each to ``QUAL``, ``VLUE``, and ``MTUM``.
    ``trend_brake_200d`` routes a sleeve's ``1/3`` weight to ``SHY`` whenever its
    completed decision close is at or below its ``sma_window``-session simple average.
    """
    if variant not in ("static_ew", "trend_brake_200d"):
        raise ValueError(f"unsupported variant: {variant!r}")
    if type(sma_window) is not int or sma_window < 1:
        raise ValueError("sma_window must be a positive int")

    sleeve_weight = 1.0 / len(RISKY_ETFS)
    min_len = sma_window if variant == "trend_brake_200d" else 1
    weights: dict[str, float] = {}
    trend_on: dict[str, bool] = {}
    sma_values: dict[str, float] = {}
    defensive_weight = 0.0

    for symbol in RISKY_ETFS:
        if symbol not in closes:
            raise ValueError(f"missing required sleeve series: {symbol}")
        history = _validated_close_history(closes[symbol], symbol, decision_session, min_len)
        close_now = float(history.iloc[-1])
        if variant == "static_ew":
            weights[symbol] = sleeve_weight
            trend_on[symbol] = True
            sma_values[symbol] = math.nan
            continue
        sma = float(history.iloc[-sma_window:].mean())
        sma_values[symbol] = sma
        is_above = close_now > sma
        trend_on[symbol] = is_above
        if is_above:
            weights[symbol] = sleeve_weight
        else:
            defensive_weight += sleeve_weight

    if defensive_weight > 0.0:
        if DEFENSIVE_ETF not in closes:
            raise ValueError(f"missing required defensive series: {DEFENSIVE_ETF}")
        _validated_close_history(closes[DEFENSIVE_ETF], DEFENSIVE_ETF, decision_session, 1)
        weights[DEFENSIVE_ETF] = defensive_weight

    total = math.fsum(weights.values())
    if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError(f"target weights must sum to 1.0, got {total}")

    return AllocationDecision(
        decision_session=decision_session,
        variant=variant,
        weights=weights,
        sleeve_trend_on=trend_on,
        sma_values=sma_values,
    )
