"""Lead-lag Stage A (plan, Stage A): synthetic minute returns only."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from semiedge.research import leadlag_stage_a as sa

D, M = 60, sa.MINUTES


def _series(rng, scale=1.0):
    return rng.normal(0, 1e-3 * scale, (D, M))


def test_a_planted_two_minute_lead_peaks_at_lag_plus_two():
    rng = np.random.default_rng(1)
    a = _series(rng)
    b = _series(rng, 0.5)
    b[:, 2:] += 0.8 * a[:, :-2]  # B follows A two minutes later, within each day
    out = sa.xcorr(a, b, sa.bootstrap_days(D, b=200))
    assert out["peak_lag"] == 2
    assert out["peak_ci"][0] > 0.3
    zero = out["lags"].index(0)
    assert out["lo"][zero] < 0.05 < out["hi"][out["lags"].index(2)]


def test_cross_day_pairs_are_never_formed():
    rng = np.random.default_rng(2)
    a = _series(rng)
    b = np.full((D, M), np.nan)
    b[1:, :5] = a[:-1, -5:]  # B's opening minutes copy A's previous close: must not count
    stats = sa._day_stats(a, np.nan_to_num(b, nan=0.0) * 0 + b, (5,))
    assert np.isnan(sa._corr(stats.sum(axis=0))[0])


def test_residual_betas_use_only_earlier_days():
    rng = np.random.default_rng(3)
    q, s = _series(rng), _series(rng)
    y = 1.5 * q + 0.7 * s + _series(rng, 0.3)
    base = sa.residuals(y, q, s)
    assert np.isnan(base[: sa.BETA_SESSIONS]).all()  # no history, no residual
    later = y.copy()
    later[40:] += 5.0  # change the future
    np.testing.assert_allclose(sa.residuals(later, q, s)[:40], base[:40])
    today = y.copy()
    today[30] += 0.01  # change day 30 only: its betas must not move
    np.testing.assert_allclose(sa.residuals(today, q, s)[30], base[30] + 0.01)


def test_pair_factor_excludes_both_stocks_and_needs_enough_names():
    rng = np.random.default_rng(4)
    names = tuple(f"S{i}" for i in range(12))
    panel = sa.Panel([date(2020, 1, 2)] * D, {n: _series(rng) for n in names})
    f = sa.pair_factor(panel, names, "S0", "S1")
    expect = np.mean([panel.returns[n] for n in names[2:]], axis=0)
    np.testing.assert_allclose(f, expect)
    panel.returns["S5"][:, 0] = np.nan
    panel.returns["S6"][:, 0] = np.nan
    assert np.isnan(sa.pair_factor(panel, names, "S0", "S1")[:, 0]).all()  # 8 < 10 names left


def test_five_minute_blocks_propagate_missing_minutes():
    r = np.ones((2, M))
    r[0, 7] = np.nan
    five = sa.to_five(r)
    assert five.shape == (2, 78)
    assert np.isnan(five[0, 1])
    assert five[1, 1] == pytest.approx(5.0)
