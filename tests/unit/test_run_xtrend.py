"""Statistics helpers of the xtrend_v1 runner (synthetic numbers only)."""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from semiedge.backtest import xtrend as xt
from semiedge.data.schema import Adjustment, DataFeed, DataSource
from semiedge.data.store import StoredSeries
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


class _Store:
    def __init__(self, source: DataSource) -> None:
        self.source = source

    def read(self, sym: str, *, feed: DataFeed, adjustment: Adjustment) -> StoredSeries:
        frame = pd.DataFrame({"close": [1.0]}, index=pd.DatetimeIndex(["2016-01-04"]))
        return StoredSeries(
            sym, frame, feed, adjustment, self.source, datetime(2026, 11, 30, tzinfo=UTC)
        )


def test_inputs_must_be_alpaca_bars() -> None:
    """F-476: fixture or synthetic bars in the store are refused."""
    with pytest.raises(xt.XtrendDataError, match="not Alpaca SIP"):
        rx._load(_Store(DataSource.FIXTURE), ("GLD",), Adjustment.ALL)
    assert set(rx._load(_Store(DataSource.ALPACA), ("GLD",), Adjustment.ALL)) == {"GLD"}
