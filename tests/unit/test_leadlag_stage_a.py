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
    assert out["n_by_lag"][out["lags"].index(10)] == D * (M - 10)
    assert np.array(out["n_by_day_and_lag"]).shape == (D, len(sa.LAGS))
    assert out["n_by_day_and_lag"][0][out["lags"].index(-1)] == M - 1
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


FULL = np.full(D, M)


def test_residual_betas_use_only_earlier_days():
    rng = np.random.default_rng(3)
    q, s = _series(rng), _series(rng)
    y = 1.5 * q + 0.7 * s + _series(rng, 0.3)
    base, skips = sa.residuals(y, q, s, FULL)
    assert np.isnan(base[: sa.BETA_SESSIONS]).all()  # no history, no residual
    assert skips["no_history"] == sa.BETA_SESSIONS
    later = y.copy()
    later[40:] += 5.0  # change the future
    np.testing.assert_allclose(sa.residuals(later, q, s, FULL)[0][:40], base[:40])
    today = y.copy()
    today[30] += 0.01  # change day 30 only: its betas must not move
    np.testing.assert_allclose(sa.residuals(today, q, s, FULL)[0][30], base[30] + 0.01)


def test_opening_minutes_never_enter_the_fit():
    rng = np.random.default_rng(5)
    q, s = _series(rng), _series(rng)
    y = 1.5 * q + 0.7 * s + _series(rng, 0.3)
    base, _ = sa.residuals(y, q, s, FULL)
    moved = y.copy()
    moved[:30, 0] += 1.0  # historical opening minutes only
    np.testing.assert_allclose(sa.residuals(moved, q, s, FULL)[0][30:, 1:], base[30:, 1:])


def test_sessions_with_gaps_are_not_complete_and_skips_are_counted():
    rng = np.random.default_rng(6)
    q, s = _series(rng), _series(rng)
    y = 1.5 * q + _series(rng, 0.3)
    sparse = y.copy()
    sparse[:, 2:] = np.nan  # every session has just two usable minutes
    out, skips = sa.residuals(sparse, q, s, FULL)
    assert np.isnan(out).all()
    assert skips["few_complete_sessions"] == D - sa.BETA_SESSIONS
    assert skips["scored_days"] == 0
    early = FULL.copy()
    early[25] = 210  # an early close is complete with its own 210 minutes
    y2 = y.copy()
    y2[25, 210:] = np.nan
    assert sa.residuals(y2, q, s, early)[1]["few_complete_sessions"] == 0


def test_an_empty_relation_is_reported_not_raised():
    empty = np.full((D, M), np.nan)
    out = sa.xcorr(empty, empty, sa.bootstrap_days(D, b=10))
    assert out["empty"] is True


def test_pair_factor_excludes_both_stocks_and_needs_enough_names():
    rng = np.random.default_rng(4)
    names = tuple(f"S{i}" for i in range(12))
    panel = sa.Panel([date(2020, 1, 2)] * D, {n: _series(rng) for n in names}, np.full(D, M))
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


def test_version_two_counts_a_session_with_95_percent_of_minutes_as_complete():
    rng = np.random.default_rng(7)
    q, s = _series(rng), _series(rng)
    y = 1.5 * q + _series(rng, 0.3)
    holes = y.copy()
    holes[:, 100:110] = np.nan  # 10 of 389 trainable minutes missing every day (97.4% usable)
    assert np.isnan(sa.residuals(holes, q, s, FULL)[0]).all()  # version 1: never complete
    out, skips = sa.residuals(holes, q, s, FULL, complete_share=0.95)
    assert skips["scored_days"] == D - sa.BETA_SESSIONS
    assert np.isnan(out[sa.BETA_SESSIONS :, 100:110]).all()  # missing minutes stay missing


def test_the_fit_uses_usable_minutes_of_incomplete_sessions_too():
    """F-288: the 15-session gate counts complete sessions; the OLS uses every usable minute."""
    rng = np.random.default_rng(8)
    q = _series(rng)
    y = 2.0 * q + _series(rng, 0.2)
    gappy = y.copy()
    gappy[np.arange(D) % 4 == 0, 50:60] = np.nan  # every 4th session incomplete
    betas = sa.rolling_betas(gappy, q, None, FULL)
    d = 40
    window = slice(d - sa.BETA_SESSIONS, d)
    yy, qq = gappy[window, 1:].ravel(), q[window, 1:].ravel()
    ok = ~np.isnan(yy)
    x = np.column_stack([np.ones(ok.sum()), qq[ok]])
    expect = np.linalg.lstsq(x, yy[ok], rcond=None)[0]
    np.testing.assert_allclose(betas[d], expect, rtol=1e-8)


def test_a_constant_series_is_undefined_not_an_error():
    flat = np.zeros((D, M))
    out = sa.xcorr(flat, flat, sa.bootstrap_days(D, b=10))
    assert out["undefined"] is True


def test_a_constant_leader_never_reports_an_infinite_peak():
    """F-296: zero variance must give NaN, not inf, so the peak is a finite lag or undefined."""
    lead = np.full((25, M), 0.001)
    other = np.random.default_rng(64).normal(size=(25, M))
    out = sa.xcorr(lead, other, sa.bootstrap_days(25, b=10))
    assert out.get("undefined") is True
