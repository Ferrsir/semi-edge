"""Synthetic unit tests for `semiedge.backtest.portfolio_rebalance`."""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from semiedge.backtest.portfolio_rebalance import (
    FeeSchedule,
    circular_block_bootstrap,
    newey_west_ols_alpha,
    simulate_periodic_rebalance,
    statutory_fee,
)


def _frame(data: dict[str, list[float]], start: str = "2026-01-02") -> pd.DataFrame:
    n = len(next(iter(data.values())))
    idx = pd.bdate_range(start=start, periods=n)
    return pd.DataFrame(data, index=idx, dtype="float64")


def test_statutory_fee_2026_dates_and_pause() -> None:
    # Before Apr 4, 2026: SEC §31 = 0, TAF active.
    f_q1 = statutory_fee(date(2026, 3, 2), side="sell", notional=100_000.0, shares=1_000.0)
    assert math.isclose(f_q1, 1_000.0 * 0.000195 + 1_000.0 * 0.000003, rel_tol=1e-12)
    # Apr 4–Sep 30, 2026: both SEC §31 and TAF active.
    f_q2 = statutory_fee(date(2026, 6, 1), side="sell", notional=100_000.0, shares=1_000.0)
    assert math.isclose(
        f_q2,
        100_000.0 * (20.60 / 1_000_000.0) + 1_000.0 * 0.000195 + 1_000.0 * 0.000003,
        rel_tol=1e-12,
    )
    # Oct 1–Dec 31, 2026: TAF paused ($0.00), SEC §31 still active.
    f_q4 = statutory_fee(date(2026, 11, 2), side="sell", notional=100_000.0, shares=1_000.0)
    assert math.isclose(f_q4, 100_000.0 * (20.60 / 1_000_000.0) + 1_000.0 * 0.000003, rel_tol=1e-12)
    # Buys pay CAT only.
    assert math.isclose(
        statutory_fee(date(2026, 6, 1), side="buy", notional=100_000.0, shares=1_000.0),
        1_000.0 * 0.000003,
        rel_tol=1e-12,
    )


def test_simulate_rebalance_cash_accrues_shy_and_turnover_exact() -> None:
    opens = _frame({"A": [100.0, 100.0, 100.0, 200.0], "SHY": [100.0, 101.0, 102.0, 103.0]})
    closes = _frame({"A": [100.0, 100.0, 100.0, 200.0], "SHY": [100.5, 101.5, 102.5, 103.0]})
    days = [ts.date() for ts in opens.index]
    schedule = {
        days[0]: (days[1], {"A": 0.5}),  # 0.5 residual -> SHY
        days[2]: (days[3], {"A": 1.0}),
    }
    res = simulate_periodic_rebalance(
        opens,
        closes,
        "SHY",
        schedule,
        initial_equity=1_000.0,
        fees=FeeSchedule(slippage_bps_per_side=0.0, apply_2026_statutory_fees=False),
    )
    assert len(res.events) == 2
    assert math.isclose(res.events[0].one_way_turnover, 1.0, abs_tol=1e-12)
    # Before day 3 open: 5 shares of A jumped $100->$200 ($1,000) + 500/101*103 in SHY ($509.90...).
    expected_before_d3 = 1_000.0 + (500.0 / 101.0) * 103.0
    assert math.isclose(res.events[1].equity_after_cost, expected_before_d3, rel_tol=1e-12)
    assert math.isclose(res.equity_curve.iloc[-1], expected_before_d3, rel_tol=1e-12)
    shy_val = (500.0 / 101.0) * 103.0
    assert math.isclose(res.events[1].one_way_turnover, shy_val / expected_before_d3, rel_tol=1e-12)


def test_simulate_rebalance_rejects_non_causal_fill_or_leverage() -> None:
    opens = _frame({"A": [100.0, 101.0], "SHY": [100.0, 100.0]})
    closes = opens.copy()
    days = [ts.date() for ts in opens.index]
    with pytest.raises(ValueError, match="non-causal"):
        simulate_periodic_rebalance(opens, closes, "SHY", {days[1]: (days[1], {"A": 1.0})})
    with pytest.raises(ValueError, match=r"exceed 1\.0"):
        simulate_periodic_rebalance(opens, closes, "SHY", {days[0]: (days[1], {"A": 1.2})})


def test_newey_west_ols_alpha_matches_analytic_ar1_variance() -> None:
    # Constant factor + AR(1) residuals: check lag=0 equals HC0 white SE exactly,
    # and positive lag-1 residual autocorrelation inflates NW SE vs lag=0.
    rng = np.random.default_rng(7)
    n = 200
    bench = rng.normal(0.01, 0.04, size=n)
    e = np.zeros(n)
    for t in range(1, n):
        e[t] = 0.5 * e[t - 1] + rng.normal(0.0, 0.02)
    y = 0.005 + 1.1 * bench + e
    r0 = newey_west_ols_alpha(y.tolist(), [[v] for v in bench.tolist()], max_lag=0)
    r3 = newey_west_ols_alpha(y.tolist(), [[v] for v in bench.tolist()], max_lag=3)
    assert math.isclose(r0.alpha, r3.alpha, abs_tol=1e-12)
    assert math.isclose(r0.betas[0], 1.1, abs_tol=0.15)
    assert r3.alpha_se > r0.alpha_se
    assert r3.alpha_t < r0.alpha_t

    # Exact lag=0 HC0 manual check
    x = np.column_stack([np.ones(n), bench])
    xtx_inv = np.linalg.inv(x.T @ x)
    resid = y - x @ (xtx_inv @ x.T @ y)
    score = x * resid[:, None]
    hc0 = xtx_inv @ (score.T @ score) @ xtx_inv
    assert math.isclose(r0.alpha_se, math.sqrt(float(hc0[0, 0])), rel_tol=1e-12)


def test_circular_block_bootstrap_deterministic_and_positive() -> None:
    diffs = [0.02, 0.03, 0.01, 0.04, 0.02, 0.03, 0.02, 0.05]
    b1 = circular_block_bootstrap(diffs, block_size=2, draws=2000, seed=42)
    b2 = circular_block_bootstrap(diffs, block_size=2, draws=2000, seed=42)
    assert b1 == b2
    assert b1.ci_low_95 > 0.0
    assert b1.p_le_zero == 0.0
