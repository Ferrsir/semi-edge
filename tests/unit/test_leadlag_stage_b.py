"""Lead-lag Stage B (plan, Stage B): synthetic data only."""

from __future__ import annotations

import numpy as np
import pytest

from semiedge.research import leadlag_stage_a as sa
from semiedge.research import leadlag_stage_b as sb

D, M = 80, sa.MINUTES
FULL = np.full(D, M)


def _inputs(rng, effect=0.0, k=1, delay=3):
    e_l = rng.normal(0, 1e-3, (D, M))
    e_b = rng.normal(0, 1e-3, (D, M))
    q = rng.normal(0, 1e-3, (D, M))
    noise = rng.normal(0, 1e-3, (D, M))
    # B's log open path: a random walk plus a response to the leader `delay` minutes earlier
    step = noise.copy()
    step[:, delay:] += effect * e_l[:, :-delay]
    log_open_b = np.cumsum(step, axis=1)
    log_open_q = np.cumsum(q, axis=1)
    beta = np.zeros((D, 2))
    return sb.TestInputs(e_l, e_b, q, None, log_open_b, log_open_q, None, beta, FULL)


def test_window_sum_and_standardise_use_only_the_past():
    rng = np.random.default_rng(1)
    x = rng.normal(0, 1, (D, M))
    w = sb.window_sum(x, 5)
    assert np.isnan(w[:, :4]).all()
    assert w[0, 10] == pytest.approx(x[0, 6:11].sum())
    z = sb.standardise(w)
    later = x.copy()
    later[50:] *= 100  # change the future only
    np.testing.assert_allclose(sb.standardise(sb.window_sum(later, 5))[:50], z[:50])
    same_day = x.copy()
    same_day[40, 200:] = 0.0  # change later minutes of day 40
    z2 = sb.standardise(sb.window_sum(same_day, 5))
    np.testing.assert_allclose(z2[40, :200], z[40, :200])  # decisions before 200 unchanged


def test_a_planted_effect_gives_a_large_positive_t_and_the_null_does_not():
    rng = np.random.default_rng(2)
    draws = sa.bootstrap_days(D, b=200)
    hit = sb.test_statistic(sb.day_stats(_inputs(rng, effect=0.5), k=1, h=5), draws)
    assert hit["beta"] > 0
    assert hit["t"] > 5
    # a 2-minute response is already in B's price at the t+2 entry: not tradable, not found
    late = sb.test_statistic(sb.day_stats(_inputs(rng, effect=0.5, delay=2), k=1, h=5), draws)
    assert abs(late["t"]) < 4
    null = sb.test_statistic(sb.day_stats(_inputs(np.random.default_rng(3)), k=1, h=5), draws)
    assert abs(null["t"]) < 4
    assert abs(np.median(null["tstar"])) < 0.5  # null-centred bootstrap


def test_clustered_se_matches_a_direct_row_level_computation():
    rng = np.random.default_rng(4)
    stats = sb.day_stats(_inputs(rng, effect=0.2), k=1, h=5)
    beta, se = sb._cluster(stats.xtx, stats.xty, np.ones((1, D)), int((stats.rows > 0).sum()))
    a = stats.xtx.sum(0)
    b = stats.xty.sum(0)
    direct = np.linalg.solve(a, b)
    np.testing.assert_allclose(beta[0], direct)
    scores = stats.xty - stats.xtx @ direct
    g = int((stats.rows > 0).sum())
    meat = scores.T @ scores * g / (g - 1)
    ainv = np.linalg.inv(a)
    assert se[0] == pytest.approx(np.sqrt((ainv @ meat @ ainv)[1, 1]))


def test_too_few_rows_is_a_recorded_failure():
    rng = np.random.default_rng(5)
    inp = _inputs(rng)
    inp.e_leader[:, :] = np.nan
    out = sb.test_statistic(sb.day_stats(inp, k=1, h=5), sa.bootstrap_days(D, b=10))
    assert out["failed"].startswith("fewer than 500")


def test_romano_wolf_rejects_only_what_survives_the_max_statistic():
    rng = np.random.default_rng(6)
    tstar = rng.normal(0, 1, (1000, 50))
    t = rng.normal(0, 1, 50)
    t[:3] = [8.0, 6.0, 5.0]
    rej = sb.romano_wolf(t, tstar)
    assert rej[:3].all()
    assert rej.sum() == 3
    tstar[:, 10] = np.inf  # a test whose refits failed makes rejection harder, never easier
    assert sb.romano_wolf(t, tstar).sum() == 0


def test_rows_never_cross_the_session_end():
    rng = np.random.default_rng(7)
    inp = _inputs(rng)
    inp.minutes_per_day[:] = 210  # early closes everywhere
    stats = sb.day_stats(inp, k=1, h=30)
    # eligible t: 5..(210-1-3-30) -> 172 decisions per day after the 20-day warm-up
    assert stats.rows.max() <= 172
