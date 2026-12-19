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


def test_first_period_return_includes_initial_deployment_cost() -> None:
    # F-1155: flat prices, two identical rebalances, 10 bps, no statutory fees.
    opens = _frame({"A": [100.0] * 4, "SHY": [100.0] * 4})
    closes = opens.copy()
    days = [ts.date() for ts in opens.index]
    schedule = {days[0]: (days[1], {"A": 1.0}), days[2]: (days[3], {"A": 1.0})}
    res = simulate_periodic_rebalance(
        opens,
        closes,
        "SHY",
        schedule,
        fees=FeeSchedule(slippage_bps_per_side=10.0, apply_2026_statutory_fees=False),
    )
    assert math.isclose(res.total_return, -0.001, rel_tol=1e-12)
    assert math.isclose(res.period_returns[0], -0.001, rel_tol=1e-12)
    assert math.isclose(res.period_returns[1], 0.0, abs_tol=1e-15)
    compounded = math.prod(1.0 + r for r in res.period_returns) - 1.0
    assert math.isclose(compounded, res.total_return, rel_tol=1e-12)


def test_fill_must_be_next_session_and_decision_in_frame() -> None:
    # F-1160: a later-than-next fill, or an unknown decision day, fails closed.
    opens = _frame({"A": [100.0] * 4, "SHY": [100.0] * 4})
    days = [ts.date() for ts in opens.index]
    with pytest.raises(ValueError, match="not the next session"):
        simulate_periodic_rebalance(opens, opens.copy(), "SHY", {days[0]: (days[2], {"A": 1.0})})
    with pytest.raises(ValueError, match=r"decision_session .* not in price frame"):
        simulate_periodic_rebalance(
            opens, opens.copy(), "SHY", {date(2025, 1, 2): (days[1], {"A": 1.0})}
        )


def test_newey_west_exact_hand_computation_with_lag() -> None:
    # F-1158: independent exact-rational scalar computation (one factor, lag 2, n=8).
    from fractions import Fraction

    y = [
        Fraction(3, 100),
        Fraction(-1, 50),
        Fraction(1, 25),
        Fraction(0),
        Fraction(-3, 100),
        Fraction(1, 20),
        Fraction(-1, 100),
        Fraction(1, 50),
    ]
    xs = [
        Fraction(1, 50),
        Fraction(-1, 100),
        Fraction(3, 100),
        Fraction(-2, 100),
        Fraction(-1, 50),
        Fraction(4, 100),
        Fraction(0),
        Fraction(1, 100),
    ]
    n = len(y)
    mx, my = sum(xs) / n, sum(y) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    beta = sum((x - mx) * (v - my) for x, v in zip(xs, y, strict=True)) / sxx
    alpha = my - beta * mx
    resid = [v - alpha - beta * x for x, v in zip(xs, y, strict=True)]
    # X'X inverse for [1, x]
    sx, sxx_raw = sum(xs), sum(x * x for x in xs)
    det = n * sxx_raw - sx * sx
    inv = [[sxx_raw / det, -sx / det], [-sx / det, Fraction(n) / det]]
    scores = [(r, r * x) for x, r in zip(xs, resid, strict=True)]

    def gamma(lag: int) -> list[list[Fraction]]:
        g = [[Fraction(0), Fraction(0)], [Fraction(0), Fraction(0)]]
        for t in range(lag, n):
            for i in range(2):
                for j in range(2):
                    g[i][j] += scores[t][i] * scores[t - lag][j]
        return g

    s_mat = gamma(0)
    for lag in (1, 2):
        w = 1 - Fraction(lag, 3)
        g = gamma(lag)
        for i in range(2):
            for j in range(2):
                s_mat[i][j] += w * (g[i][j] + g[j][i])
    # (inv @ S @ inv)[0][0]
    tmp = [[sum(inv[i][k] * s_mat[k][j] for k in range(2)) for j in range(2)] for i in range(2)]
    var00 = sum(tmp[0][k] * inv[k][0] for k in range(2))

    res = newey_west_ols_alpha([float(v) for v in y], [[float(v)] for v in xs], max_lag=2)
    assert math.isclose(res.alpha, float(alpha), rel_tol=1e-9)
    assert math.isclose(res.betas[0], float(beta), rel_tol=1e-9)
    assert math.isclose(res.alpha_se, math.sqrt(float(var00)), rel_tol=1e-9)
