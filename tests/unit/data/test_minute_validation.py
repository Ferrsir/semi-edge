"""1-minute validation report (lead-lag plan, step 3): hand-built bars only."""

from __future__ import annotations

from datetime import UTC, date, datetime

import numpy as np
import pandas as pd

from semiedge.data.calendar import TradingCalendar
from semiedge.data.intraday import INTRADAY_INDEX_NAME, session_bar_starts
from semiedge.research.minute_validation import _runs, validate

CAL = TradingCalendar()
DAY = date(2026, 11, 13)
NEXT = date(2026, 11, 16)


def _frame(sessions: list[date], drop: slice | None = None, zero: slice | None = None):
    idx = session_bar_starts(CAL, sessions[0], minutes=1)
    for s in sessions[1:]:
        idx = idx.append(session_bar_starts(CAL, s, minutes=1))
    n = len(idx)
    f = pd.DataFrame(
        {"open": np.full(n, 100.0), "high": 101.0, "low": 99.0, "close": 100.0, "volume": 1000.0},
        index=pd.DatetimeIndex(idx, name=INTRADAY_INDEX_NAME),
    )
    if zero is not None:
        f.iloc[zero, f.columns.get_loc("volume")] = 0.0
    if drop is not None:
        f = f.drop(f.index[drop])
    return f, "ab" * 32, datetime(2026, 11, 28, tzinfo=UTC).isoformat()


def test_runs_finds_every_block():
    assert _runs(np.array([0, 1, 1, 0, 1], dtype=bool)) == [(1, 2), (4, 4)]
    assert _runs(np.zeros(3, dtype=bool)) == []


def test_counts_missing_zero_volume_and_probable_halts():
    frames = {
        "AAA": _frame([DAY, NEXT], drop=slice(100, 110), zero=slice(200, 203)),
        "BBB": _frame([DAY, NEXT]),
        "CCC": _frame([DAY, NEXT]),
    }
    reports = {
        r.symbol: r
        for r in validate(frames, ("AAA", "BBB", "CCC", "DDD"), start=DAY, end=NEXT, calendar=CAL)
    }
    a = reports["AAA"]
    assert a.expected_minutes == 780
    assert a.missing_minutes == 13  # 10 dropped + 3 zero-volume
    assert a.zero_volume_minutes == 3
    assert len(a.probable_halts) == 1  # the 10-minute gap; the 3-minute zero run is too short
    assert a.probable_halts[0]["minutes"] == 10
    assert reports["BBB"].missing_minutes == 0
    assert reports["DDD"].present_minutes == 0  # no file: everything missing, nothing invented
    assert reports["DDD"].sha256 is None


def test_a_gap_spanning_two_sessions_is_two_runs_not_one():
    frames = {"AAA": _frame([DAY, NEXT], drop=slice(386, 394)), "BBB": _frame([DAY, NEXT])}
    a = validate(frames, ("AAA", "BBB"), start=DAY, end=NEXT, calendar=CAL)[0]
    assert a.missing_minutes == 8
    assert a.probable_halts == []  # 4 + 4 minutes: neither run reaches 5
