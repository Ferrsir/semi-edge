"""Frozen baseline timing/risk/exit tests on hand-built bars, never vendor observations."""

from __future__ import annotations

import math
from datetime import date
from fractions import Fraction

import pandas as pd
import pytest

from semiedge.backtest.core_exposure import BaselineReplay, Entry, Position, entry_cap, replay
from semiedge.config.loader import load_risk_profile
from semiedge.config.models import CostSettings
from semiedge.data.calendar import TradingCalendar
from semiedge.risk.types import EntryProposal, HaltKind
from semiedge.strategy.core_exposure import SYMBOLS, daily_features, signal

pytestmark = pytest.mark.safety
CAL = TradingCalendar()
DAYS = CAL.sessions_in_range(date(2024, 1, 2), date(2025, 3, 1))
DAY = DAYS[220]


@pytest.fixture
def account(config_dir):
    costs = CostSettings(
        slippage_bps=0.0, commission_per_share=0.0, commission_per_order=0.0, sell_fee_rate=0.0
    )
    return BaselineReplay(load_risk_profile(config_dir, "5k"), costs, CAL)


def _frame(n=240):
    close = [100 + i * 0.05 for i in range(n)]
    return pd.DataFrame(
        {
            "open": close,
            "high": [x + 0.5 for x in close],
            "low": [x - 0.5 for x in close],
            "close": close,
            "volume": [1000.0] * n,
        },
        index=pd.DatetimeIndex(DAYS[:n], name="session", dtype="datetime64[ns]"),
        dtype="float64",
    )


def _row(*, o=100.0, high=101.0, low=99.0, close=100.0, sma200=90.0, atr14=1.0):
    return pd.Series(
        {"open": o, "high": high, "low": low, "close": close, "sma200": sma200, "atr14": atr14},
        dtype="float64",
    )


def _rows(row):
    return {s: row.copy() for s in SYMBOLS}


def _entry(qty=10, limit=101.0, stop=95.0, target=110.0):
    proposal = EntryProposal(
        "SPY", DAY, DAY, "core_exposure_v1", "1", 1, 0.0, 100.0, 1.0, stop, target, qty
    )
    return Entry(proposal, qty, limit, 50.0)


def test_features_require_200_complete_closes_and_do_not_read_future():
    frame = _frame()
    all_features = daily_features(frame, DAYS[:240])
    prefix = daily_features(frame.iloc[:220], DAYS[:220])
    pd.testing.assert_frame_equal(prefix, all_features.iloc[:220])
    assert signal("SPY", DAYS[198], all_features.iloc[198]).reason == "insufficient_history"
    assert signal("SPY", DAYS[199], all_features.iloc[199]).eligible
    poison = frame.copy()
    poison.iloc[220:, :4] *= 100
    pd.testing.assert_frame_equal(daily_features(poison, DAYS[:240]).iloc[:220], prefix)


def test_missing_session_breaks_sma_and_atr_instead_of_filling_forward():
    frame = _frame().drop(pd.Timestamp(DAYS[210]))
    f = daily_features(frame, DAYS[:240])
    assert signal("SPY", DAYS[210], f.iloc[210]).reason == "missing_close"
    assert math.isnan(f.iloc[211]["atr14"])
    assert math.isnan(f.iloc[239]["sma200"])


def test_invalid_ohlc_is_not_a_signal_or_a_fill_bar():
    frame = _frame()
    frame.iloc[210, frame.columns.get_loc("low")] = 1000.0
    f = daily_features(frame, DAYS[:240])
    assert signal("SPY", DAYS[210], f.iloc[210]).reason == "missing_close"
    assert math.isnan(f.iloc[210]["open"])


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (_row(close=90.0), "below_sma200"),
        (_row(atr14=math.nan), "atr_undefined"),
        (_row(close=math.nan), "missing_close"),
    ],
)
def test_invalid_or_ineligible_signals_have_explicit_reasons(row, reason):
    assert signal("SPY", DAY, row).reason == reason


@pytest.mark.parametrize(
    ("qty", "stop", "budget", "allocation", "remaining"),
    [
        (3, 95.0, 10.0, 400.0, 400.0),
        (11, 99.1, 50.0, 1250.0, 1111.1),
        (12, 1.1, 0.1, 100.0, 100.0),
    ],
)
def test_price_cap_cannot_round_above_any_exact_budget(qty, stop, budget, allocation, remaining):
    cap = Fraction(entry_cap(qty, stop, budget, allocation, remaining))
    assert qty * (cap - Fraction(stop)) <= Fraction(budget)
    assert qty * cap <= min(Fraction(allocation), Fraction(remaining))


def test_gap_above_limit_expires_full_entry_without_resizing(account):
    account.entries = [_entry()]
    account.open_session(DAY, _rows(_row(o=102.0, high=103.0, low=101.0, close=102.0)))
    assert account.cash == 5000.0
    assert not account.positions
    assert not account.entries
    assert account.events[-1]["reason"] == "entry_over_risk_cap"
    assert account.events[-1]["qty"] == 10


def test_favourable_entry_keeps_full_approved_quantity(account):
    account.entries = [_entry()]
    account.open_session(DAY, _rows(_row()))
    assert account.positions["SPY"].qty == 10
    assert account.cash == 4000.0


def test_fill_through_stop_waits_for_later_open_and_missing_bars_preserve_exit(account):
    account.entries = [_entry(stop=101.0, target=110.0)]
    account.open_session(DAY, _rows(_row()))
    assert account.positions["SPY"].exit_intent == "entry_through_level"
    assert len(account.events) == 1
    missing = _row(o=math.nan, high=math.nan, low=math.nan, close=math.nan)
    account.open_session(DAYS[221], _rows(missing))
    assert account.positions["SPY"].exit_intent == "entry_through_level"
    account.open_session(DAYS[222], _rows(_row(o=98.0, low=97.0, high=99.0, close=98.0)))
    assert not account.positions
    assert account.events[-1]["price"] == 98.0
    assert account.events[-1]["reason"] == "entry_through_level"


def test_same_entry_bar_stop_wins_a_target_tie(account):
    account.entries = [_entry()]
    account.open_session(DAY, _rows(_row(high=111.0, low=94.0)))
    assert not account.positions
    assert account.events[-1]["reason"] == "stop"
    assert account.events[-1]["price"] == 95.0


def test_gap_through_target_uses_open_and_sell_slippage(account):
    account.costs = account.costs.model_copy(update={"slippage_bps": 10.0})
    account.positions["SPY"] = Position(10, 100.0, 95.0, 110.0, 100.0, DAY)
    account.open_session(DAYS[221], _rows(_row(o=112.0, high=113.0, low=111.0, close=112.0)))
    assert account.events[-1]["price"] == pytest.approx(112 * 0.999)


def test_trailing_stop_never_moves_down_and_missing_atr_keeps_protection(account):
    account.positions["SPY"] = Position(10, 100.0, 98.0, 110.0, 100.0, DAY)
    account.update_signals(DAY, _rows(_row(close=100.0, atr14=2.0)), 5000.0, decide=True)
    assert account.positions["SPY"].stop == 98.0
    account.update_signals(DAY, _rows(_row(atr14=math.nan)), 5000.0, decide=True)
    assert account.positions["SPY"].stop == 98.0
    assert account.events[-1]["reason"] == "atr_undefined"


def test_missing_sma_creates_persistent_trend_exit(account):
    account.positions["SPY"] = Position(10, 100.0, 95.0, 110.0, 100.0, DAY)
    account.update_signals(DAY, _rows(_row(sma200=math.nan)), 5000.0, decide=True)
    assert account.positions["SPY"].exit_intent == "trend_exit"
    account.update_signals(DAYS[221], _rows(_row()), 5000.0, decide=True)
    assert account.positions["SPY"].exit_intent == "trend_exit"


def test_drawdown_halt_blocks_new_entries_but_never_a_pending_exit(account):
    account.cash = 4700.0
    account.close_session(DAY, _rows(_row()), decide=True)
    assert not account.entries
    assert any(h.kind is HaltKind.DRAWDOWN for h in account.latched)
    account.positions["SPY"] = Position(1, 100.0, 95.0, 110.0, 100.0, DAY, "trend_exit")
    account.open_session(DAYS[221], _rows(_row()))
    assert not account.positions
    assert account.events[-1]["reason"] == "trend_exit"


def test_ranked_entry_limits_reserve_aggregate_gross_capacity(account):
    account.close_session(DAY, _rows(_row(atr14=0.1)), decide=True)
    assert [e.proposal.symbol for e in account.entries] == list(SYMBOLS)
    assert sum(Fraction(e.qty) * Fraction(e.limit) for e in account.entries) <= Fraction(3750)
    assert all(
        Fraction(e.qty) * (Fraction(e.limit) - Fraction(e.proposal.stop)) <= Fraction(50)
        for e in account.entries
    )


def test_daily_loss_blocks_entries_and_recovers_next_session(account):
    account.cash = 4800.0
    account.close_session(DAY, _rows(_row(atr14=0.1)), decide=True)
    assert any(e["reason"] == "daily_loss_halt" for e in account.events)
    assert not account.entries
    assert not account.latched  # daily halt is recomputed; it is not a permanent latch
    account.close_session(DAYS[221], _rows(_row(atr14=0.1)), decide=True)
    assert account.entries


def test_drawdown_latch_survives_equity_recovery(account):
    account.cash = 4700.0
    account.close_session(DAY, _rows(_row(atr14=0.1)), decide=True)
    assert any(h.kind is HaltKind.DRAWDOWN for h in account.latched)
    account.cash = 6000.0
    account.close_session(DAYS[221], _rows(_row(atr14=0.1)), decide=True)
    assert any(h.kind is HaltKind.DRAWDOWN for h in account.latched)
    assert not account.entries


def test_replay_is_deterministic_and_future_prices_do_not_change_prior_equity(account):
    frames = {s: _frame() for s in SYMBOLS}
    a = replay(frames, DAYS[199], DAYS[230], account.risk, account.costs)
    b = replay(
        dict(reversed(list(frames.items()))), DAYS[199], DAYS[230], account.risk, account.costs
    )
    assert a == b
    prefix = replay(frames, DAYS[199], DAYS[219], account.risk, account.costs)
    assert prefix["equity_curve"] == a["equity_curve"][:21]
    assert a["benchmark_75pct_spy"]["entries"] == 1
    assert all(e["session"] > DAYS[199].isoformat() for e in a["events"] if e.get("side") == "buy")
    assert all(r["cash"] >= 0 for r in a["equity_curve"])


def test_missing_required_symbol_refuses_whole_replay(account):
    with pytest.raises(ValueError, match="exactly SPY, QQQ and IWM"):
        replay(
            {"SPY": _frame(), "QQQ": _frame()}, DAYS[199], DAYS[230], account.risk, account.costs
        )
