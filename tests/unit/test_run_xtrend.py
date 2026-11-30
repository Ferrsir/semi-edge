"""Statistics helpers of the xtrend_v1 runner (synthetic numbers only)."""

from __future__ import annotations

import numpy as np
import pytest

from semiedge.research import run_xtrend as rx


def test_min_track_record_matches_the_normal_case() -> None:
    rng = np.random.default_rng(0)
    x = 0.01 + 0.04 * rng.standard_normal(200_000)
    sr = x.mean() / x.std(ddof=1)
    # normal returns: skew 0, kurtosis 3 -> 1 + (1 + sr^2 / 2) (z / sr)^2
    expected = 1 + (1 + sr**2 / 2) * (rx.Z_95 / sr) ** 2
    assert rx.min_track_record_months(x) == pytest.approx(expected, rel=1e-2)


def test_min_track_record_is_infinite_without_a_positive_sharpe() -> None:
    assert rx.min_track_record_months(np.array([-0.01, 0.0, -0.02, 0.01])) == float("inf")


def test_sharpe_diff_interval_is_seeded_and_centred() -> None:
    rng = np.random.default_rng(1)
    a = 0.01 + 0.03 * rng.standard_normal(118)
    b = 0.005 + 0.03 * rng.standard_normal(118)
    lo, hi = rx.sharpe_diff_interval(a, b)
    assert (lo, hi) == tuple(rx.sharpe_diff_interval(a, b))  # seeded
    point = (a.mean() / a.std(ddof=1) - b.mean() / b.std(ddof=1)) * np.sqrt(12)
    assert lo < point < hi
