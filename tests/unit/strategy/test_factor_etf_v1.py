"""Synthetic unit and lookahead tests for `semiedge.strategy.factor_etf_v1`."""

from __future__ import annotations

import math
from datetime import date

import pandas as pd
import pytest

from semiedge.strategy.factor_etf_v1 import (
    DEFENSIVE_ETF,
    RISKY_ETFS,
    quarterly_rebalance_dates,
    target_weights,
)


def _series(values: list[float], start: str = "2024-01-01") -> pd.Series[float]:
    idx = pd.bdate_range(start=start, periods=len(values))
    return pd.Series(values, index=idx, dtype="float64")


def test_quarterly_rebalance_dates_excludes_partial_trailing_quarter() -> None:
    days = [
        date(2025, 3, 28),
        date(2025, 3, 31),
        date(2025, 4, 1),
        date(2025, 6, 30),
        date(2025, 7, 1),
        date(2025, 9, 30),
    ]
    assert quarterly_rebalance_dates(days) == [date(2025, 3, 31), date(2025, 6, 30)]


def test_quarterly_rebalance_dates_rejects_unsorted_or_duplicate() -> None:
    with pytest.raises(ValueError, match="sorted and unique"):
        quarterly_rebalance_dates([date(2025, 3, 31), date(2025, 3, 30)])
    with pytest.raises(ValueError, match="sorted and unique"):
        quarterly_rebalance_dates([date(2025, 3, 31), date(2025, 3, 31)])


def test_static_ew_assigns_equal_thirds() -> None:
    closes = {sym: _series([100.0, 101.0, 102.0]) for sym in RISKY_ETFS}
    day = closes["QUAL"].index[-1].date()
    dec = target_weights(closes, day, variant="static_ew")
    assert set(dec.weights) == set(RISKY_ETFS)
    assert math.isclose(sum(dec.weights.values()), 1.0, abs_tol=1e-12)
    for sym in RISKY_ETFS:
        assert math.isclose(dec.weights[sym], 1.0 / 3.0, abs_tol=1e-12)
        assert dec.sleeve_trend_on[sym] is True


def test_trend_brake_routes_below_sma_sleeves_to_shy() -> None:
    rising = [100.0 + i for i in range(10)]
    falling = [110.0 - i for i in range(10)]
    flat = [100.0] * 10
    closes = {
        "QUAL": _series(rising),
        "VLUE": _series(falling),
        "MTUM": _series(flat),
        "SHY": _series([80.0] * 10),
    }
    day = closes["QUAL"].index[-1].date()
    dec = target_weights(closes, day, variant="trend_brake_200d", sma_window=5)
    assert dec.sleeve_trend_on == {"QUAL": True, "VLUE": False, "MTUM": False}
    assert math.isclose(dec.weights["QUAL"], 1.0 / 3.0, abs_tol=1e-12)
    assert math.isclose(dec.weights[DEFENSIVE_ETF], 2.0 / 3.0, abs_tol=1e-12)
    assert "VLUE" not in dec.weights
    assert "MTUM" not in dec.weights


def test_trend_brake_future_poisoning_invariance() -> None:
    base = [100.0 + 0.5 * i for i in range(12)]
    poisoned = [*base[:8], 1.0, 9999.0, 1.0, 9999.0]
    day = _series(base).index[7].date()
    c1 = {s: _series(base) for s in (*RISKY_ETFS, DEFENSIVE_ETF)}
    c2 = {s: _series(poisoned) for s in (*RISKY_ETFS, DEFENSIVE_ETF)}
    d1 = target_weights(c1, day, variant="trend_brake_200d", sma_window=5)
    d2 = target_weights(c2, day, variant="trend_brake_200d", sma_window=5)
    assert d1 == d2


def test_fails_closed_on_short_history_or_nan_or_missing_shy() -> None:
    short = {s: _series([100.0] * 4) for s in (*RISKY_ETFS, DEFENSIVE_ETF)}
    day = short["QUAL"].index[-1].date()
    with pytest.raises(ValueError, match="at least 5 completed sessions"):
        target_weights(short, day, variant="trend_brake_200d", sma_window=5)

    nan_closes = {s: _series([100.0] * 5) for s in (*RISKY_ETFS, DEFENSIVE_ETF)}
    nan_closes["MTUM"].iloc[2] = float("nan")
    with pytest.raises(ValueError, match="non-finite"):
        target_weights(
            nan_closes,
            nan_closes["QUAL"].index[-1].date(),
            variant="trend_brake_200d",
            sma_window=5,
        )

    no_shy = {s: _series([100.0] * 5) for s in RISKY_ETFS}
    with pytest.raises(ValueError, match="missing required defensive series"):
        target_weights(
            no_shy, no_shy["QUAL"].index[-1].date(), variant="trend_brake_200d", sma_window=5
        )
