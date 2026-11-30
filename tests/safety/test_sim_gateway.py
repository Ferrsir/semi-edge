"""SimGateway (intraday_execution.md §4, #162): bar fills, protection rules, no shorting,
cash settlement, account snapshot, and no Alpaca import. Hand-built bars; no network."""

from __future__ import annotations

import ast
import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from semiedge.broker.gateway import BrokerOrderStatus, OrderRejected, OrderRequest
from semiedge.broker.sim import SimBar, SimGateway
from semiedge.clock import FrozenClock
from semiedge.data.calendar import TradingCalendar
from semiedge.execution.client_ids import make_client_order_id, namespace, parse_client_order_id
from semiedge.risk.types import OrderSide

pytestmark = pytest.mark.safety
NS = namespace("sim-store")
DAY = date(2026, 3, 2)
T0 = datetime(2026, 3, 2, 14, 30, tzinfo=UTC)  # 09:30 New York
CAL = TradingCalendar()


def _bar(o, h=None, lo=None, c=None):
    return SimBar(
        o, h if h is not None else o, lo if lo is not None else o, c if c is not None else o, 1000.0
    )


def _k(k):
    return T0 + timedelta(minutes=5 * k)


def _gw(model="unrestricted", slip=0.0, cash=5000.0):
    clock = FrozenClock(_k(1))
    gw = SimGateway(cash, model, slip, parse_client_order_id, CAL, clock, NS)
    gw.start_session(DAY)
    return gw, clock


def _cid(kind, symbol="NVDA", attempt=1):
    return make_client_order_id(NS, kind, DAY, symbol, attempt)


def _buy(qty=10, symbol="NVDA"):
    return OrderRequest(_cid("entry", symbol), symbol, OrderSide.BUY, qty, "market", "day")


def _oco(qty=10, target=102.0, stop=99.0, symbol="NVDA"):
    return OrderRequest(
        _cid("protection", symbol), symbol, OrderSide.SELL, qty, "limit", "day", "oco", target, stop
    )


def _entered(slip=0.0, model="unrestricted"):
    """Buy decided after bar 0, filled at bar 1's open of 100."""
    gw, clock = _gw(model, slip)
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    gw.send_order(_buy())
    gw.on_bar(_k(1), {"NVDA": _bar(100.0, 100.5, 99.5, 100.2)})
    return gw, clock


def test_market_buy_fills_at_the_next_bar_open_plus_slippage():
    gw, _ = _entered(slip=10.0)
    (fill,) = gw.list_fills(after=T0 - timedelta(days=1))
    assert fill.price == pytest.approx(100.1)
    (pos,) = gw.get_positions()
    assert (pos.symbol, pos.qty) == ("NVDA", 10.0)
    assert gw.cash == pytest.approx(5000 - 1001.0)


def test_protection_is_live_on_the_entry_bar_without_a_gap_test():
    gw, _ = _entered()
    gw.send_order(_oco(stop=99.6))  # the entry bar's low of 99.5 touches the stop
    stop_fill = gw.list_fills(after=T0 - timedelta(days=1))[-1]
    assert stop_fill.side is OrderSide.SELL
    assert stop_fill.price == pytest.approx(99.6)
    assert gw.get_positions() == ()


def test_protection_untouched_on_the_entry_bar_waits_for_the_next_bar():
    gw, _ = _entered()
    gw.send_order(_oco())
    assert len(gw.list_fills(after=T0 - timedelta(days=1))) == 1
    gw.on_bar(_k(2), {"NVDA": _bar(100.0, 102.5, 99.8, 102.0)})
    assert gw.list_fills(after=T0 - timedelta(days=1))[-1].price == pytest.approx(102.0)


def test_gap_through_the_stop_fills_at_the_open():
    gw, _ = _entered()
    gw.send_order(_oco())
    gw.on_bar(_k(2), {"NVDA": _bar(98.0, 98.5, 97.0, 98.2)})
    assert gw.list_fills(after=T0 - timedelta(days=1))[-1].price == pytest.approx(98.0)


def test_a_bar_touching_both_levels_counts_as_the_stop():
    gw, _ = _entered(slip=10.0)
    gw.send_order(_oco())
    gw.on_bar(_k(2), {"NVDA": _bar(100.0, 102.5, 98.5, 100.0)})
    assert gw.list_fills(after=T0 - timedelta(days=1))[-1].price == pytest.approx(99.0 * 0.999)


def test_rejections_duplicate_foreign_buying_power_and_shorting():
    gw, _ = _entered()
    with pytest.raises(OrderRejected) as dup:
        gw.send_order(_buy())
    assert dup.value.duplicate_client_order_id is True
    with pytest.raises(OrderRejected):
        gw.send_order(_buy(qty=1000, symbol="AMD"))  # no price for AMD yet
    gw.on_bar(_k(2), {"NVDA": _bar(100.0), "AMD": _bar(100.0)})
    with pytest.raises(OrderRejected, match="buying power"):
        gw.send_order(_buy(qty=100, symbol="AMD"))
    gw.send_order(_oco())
    flatten = OrderRequest(_cid("flatten"), "NVDA", OrderSide.SELL, 1, "market", "day")
    with pytest.raises(OrderRejected, match="no shorting"):
        gw.send_order(flatten)  # the OCO already covers all 10 shares


def test_cancel_then_flatten_sells_at_the_next_open():
    gw, _ = _entered(slip=10.0)
    oco = gw.send_order(_oco())
    gw.request_cancel(oco.broker_order_id)
    assert gw.lookup_order(oco.client_order_id).status is BrokerOrderStatus.CANCELED
    gw.send_order(OrderRequest(_cid("flatten"), "NVDA", OrderSide.SELL, 10, "market", "day"))
    gw.on_bar(_k(2), {"NVDA": _bar(101.0, 103.0, 98.0, 101.0)})
    assert gw.list_fills(after=T0 - timedelta(days=1))[-1].price == pytest.approx(101.0 * 0.999)
    assert gw.get_positions() == ()


def test_cash_account_settles_sales_next_session():
    gw, _ = _entered(model="cash")
    gw.send_order(OrderRequest(_cid("flatten"), "NVDA", OrderSide.SELL, 10, "market", "day"))
    gw.on_bar(_k(2), {"NVDA": _bar(100.0)})
    assert gw.cash == pytest.approx(4000.0)
    assert gw.unsettled == pytest.approx(1000.0)
    assert gw.get_account_snapshot().buying_power == pytest.approx(4000.0)
    gw.start_session(date(2026, 3, 3))
    assert gw.cash == pytest.approx(5000.0)
    assert gw.unsettled == 0.0


def test_account_snapshot_is_valid_during_and_after_the_session():
    gw, clock = _entered()
    snap = gw.get_account_snapshot()
    assert snap.market_is_open is True
    assert snap.equity == pytest.approx(5000.0 + 10 * 0.2)  # marked at the 100.2 close
    clock.advance(timedelta(hours=8))
    after = gw.get_account_snapshot()
    assert after.market_is_open is False
    assert after.next_open > after.as_of


def test_bars_must_arrive_in_order():
    gw, _ = _entered()
    with pytest.raises(ValueError, match="time order"):
        gw.on_bar(_k(1), {"NVDA": _bar(100.0)})


def test_sim_module_never_imports_alpaca():
    source = Path(__import__("semiedge.broker.sim", fromlist=["x"]).__file__).read_text()
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    assert not any(n == "alpaca" or n.startswith("alpaca.") for n in names)
    assert "semiedge.safety.broker" not in names


# ---------------------------------------------------------- F-183: cash never goes negative

MODELS = ("unrestricted", "margin_pdt", "cash")


@pytest.mark.parametrize("model", MODELS)
def test_pending_buys_reserve_buying_power(model):
    """Two 8-share buys at $100 from $1,000: the second exceeds what the first left (F-183)."""
    gw, _ = _gw(model, cash=1000.0)
    gw.on_bar(_k(0), {"NVDA": _bar(100.0), "AMD": _bar(100.0)})
    gw.send_order(_buy(8, "NVDA"))
    assert gw.get_account_snapshot().buying_power == pytest.approx(200.0)
    with pytest.raises(OrderRejected, match="buying power"):
        gw.send_order(_buy(8, "AMD"))
    gw.send_order(_buy(2, "AMD"))  # exactly what is left still fits
    gw.on_bar(_k(1), {"NVDA": _bar(100.0), "AMD": _bar(100.0)})
    assert gw.cash == pytest.approx(0.0)
    assert {p.symbol: p.qty for p in gw.get_positions()} == {"NVDA": 8.0, "AMD": 2.0}


@pytest.mark.parametrize("model", MODELS)
def test_a_canceled_pending_buy_releases_its_reservation(model):
    gw, _ = _gw(model, cash=1000.0)
    gw.on_bar(_k(0), {"NVDA": _bar(100.0), "AMD": _bar(100.0)})
    first = gw.send_order(_buy(8, "NVDA"))
    gw.request_cancel(first.broker_order_id)
    assert gw.get_account_snapshot().buying_power == pytest.approx(1000.0)
    gw.send_order(_buy(8, "AMD"))


@pytest.mark.parametrize("model", MODELS)
def test_a_gap_that_makes_a_buy_unaffordable_rejects_it_and_changes_nothing(model):
    gw, _ = _gw(model, cash=1000.0)
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    sent = gw.send_order(_buy(10))  # $1,000 at the estimate: accepted
    gw.on_bar(_k(1), {"NVDA": _bar(110.0)})  # the open gaps up 10%: $1,100 > $1,000
    order = gw.lookup_order(sent.client_order_id)
    assert order is not None
    assert (order.status, order.filled_qty, order.filled_avg_price) == (
        BrokerOrderStatus.REJECTED,
        0,
        None,
    )
    assert gw.cash == pytest.approx(1000.0)
    assert gw.get_positions() == ()
    assert gw.list_fills(after=T0 - timedelta(days=1)) == ()


@pytest.mark.parametrize("model", MODELS)
def test_same_bar_buys_fill_in_send_order_and_the_unaffordable_one_is_rejected(model):
    gw, _ = _gw(model, cash=1000.0)
    gw.on_bar(_k(0), {"NVDA": _bar(100.0), "AMD": _bar(100.0)})
    a = gw.send_order(_buy(4, "NVDA"))
    b = gw.send_order(_buy(4, "AMD"))
    gw.on_bar(_k(1), {"NVDA": _bar(130.0), "AMD": _bar(130.0)})  # $520 each against $1,000
    assert gw.lookup_order(a.client_order_id).status is BrokerOrderStatus.FILLED
    assert gw.lookup_order(b.client_order_id).status is BrokerOrderStatus.REJECTED
    assert gw.cash == pytest.approx(480.0)
    assert gw.cash >= 0


@pytest.mark.parametrize("model", MODELS)
def test_slippage_counts_against_affordability(model):
    gw, _ = _gw(model, slip=10.0, cash=1000.0)
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    sent = gw.send_order(_buy(10))
    gw.on_bar(_k(1), {"NVDA": _bar(100.0)})  # 10 x 100.10 = $1,001 > $1,000
    assert gw.lookup_order(sent.client_order_id).status is BrokerOrderStatus.REJECTED
    assert gw.cash == pytest.approx(1000.0)


# ------------------------------------------------- F-184..F-187 (Codex review of #164)


def test_unsupported_order_shapes_are_rejected_not_filled_as_market():
    gw, _ = _gw()
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    limit = OrderRequest(_cid("entry"), "NVDA", OrderSide.BUY, 1, "limit", "day", limit_price=90.0)
    with pytest.raises(OrderRejected, match="SIM supports"):
        gw.send_order(limit)
    for tif in ("opg", "gtc"):
        req = OrderRequest(_cid("entry", attempt=2), "NVDA", OrderSide.BUY, 1, "market", tif)
        with pytest.raises(OrderRejected, match="SIM supports"):
            gw.send_order(req)
    assert gw.list_orders(status="all", after=None) == ()


def test_open_day_orders_expire_when_the_next_session_starts():
    gw, _ = _gw()
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    sent = gw.send_order(_buy())
    gw.start_session(DAY)  # same session: nothing expires
    assert gw.lookup_order(sent.client_order_id).status is BrokerOrderStatus.ACCEPTED
    gw.start_session(CAL.next_session(DAY))
    order = gw.lookup_order(sent.client_order_id)
    assert (order.status, order.filled_qty) == (BrokerOrderStatus.EXPIRED, 0)
    assert gw.get_account_snapshot().buying_power == pytest.approx(5000.0)  # reservation freed


def test_ids_from_another_namespace_are_refused():
    gw, _ = _gw()
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    foreign = make_client_order_id(namespace("foreign-store"), "entry", DAY, "NVDA", 1)
    with pytest.raises(OrderRejected, match="namespace"):
        gw.send_order(OrderRequest(foreign, "NVDA", OrderSide.BUY, 1, "market", "day"))


def test_settlement_happens_once_per_new_session_and_never_backwards():
    gw, _ = _entered(model="cash")
    gw.start_session(DAY)
    gw.send_order(OrderRequest(_cid("flatten"), "NVDA", OrderSide.SELL, 10, "market", "day"))
    gw.on_bar(_k(2), {"NVDA": _bar(100.0)})
    gw.start_session(DAY)  # repeated: proceeds stay unsettled
    assert (gw.cash, gw.unsettled) == (4000.0, 1000.0)
    with pytest.raises(ValueError, match="session"):
        gw.start_session(date(2026, 2, 27))  # backwards
    with pytest.raises(ValueError, match="session"):
        gw.start_session(date(2026, 3, 7))  # a Saturday
    gw.start_session(CAL.next_session(DAY))
    assert (gw.cash, gw.unsettled) == (5000.0, 0.0)


@pytest.mark.parametrize(
    "bad",
    [
        SimBar(float("nan"), 100.0, 100.0, 100.0, 1000.0),
        SimBar(100.0, 99.0, 98.0, 100.0, 1000.0),  # high below the close
        SimBar(100.0, 101.0, 102.0, 100.0, 1000.0),  # low above the high
        SimBar(-1.0, 1.0, -2.0, 0.5, 1000.0),
        SimBar(100.0, 100.0, 100.0, 100.0, -5.0),
        SimBar(100.0, 100.0, 100.0, 100.0, float("inf")),
    ],
)
def test_an_invalid_bar_is_refused_and_changes_nothing(bad):
    gw, _ = _gw()
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    sent = gw.send_order(_buy(1))
    before = (gw.cash, gw.get_positions(), gw.lookup_order(sent.client_order_id).status)
    with pytest.raises(ValueError, match="bar"):
        gw.on_bar(_k(1), {"NVDA": bad, "AMD": _bar(50.0)})
    assert (gw.cash, gw.get_positions(), gw.lookup_order(sent.client_order_id).status) == before
    gw.on_bar(_k(1), {"NVDA": _bar(100.0)})  # the cursor did not move: k(1) is still next
    assert gw.lookup_order(sent.client_order_id).status is BrokerOrderStatus.FILLED


def test_a_naive_bar_time_is_refused():
    gw, _ = _gw()
    naive = datetime(2026, 3, 2, 14, 30)  # noqa: DTZ001 - the naive time is the input under test
    with pytest.raises(ValueError, match="bar"):
        gw.on_bar(naive, {"NVDA": _bar(100.0)})


# ------------------------------------------------- F-246..F-250 (Codex review of d665118)


def test_trading_needs_a_started_session_and_bars_from_it():
    clock = FrozenClock(_k(1))
    gw = SimGateway(5000.0, "cash", 0.0, parse_client_order_id, CAL, clock, NS)
    with pytest.raises(ValueError, match="start_session"):
        gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    with pytest.raises(OrderRejected, match="session"):
        gw.send_order(_buy())
    gw.start_session(DAY)
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    next_day = T0 + timedelta(days=1)  # 2026-03-03, a session not yet started
    with pytest.raises(ValueError, match="current session"):
        gw.on_bar(next_day, {"NVDA": _bar(100.0)})


def test_same_day_proceeds_never_settle_on_the_first_session_call():
    gw, _ = _entered(model="cash")
    gw.send_order(OrderRequest(_cid("flatten"), "NVDA", OrderSide.SELL, 10, "market", "day"))
    gw.on_bar(_k(2), {"NVDA": _bar(100.0)})
    gw.start_session(DAY)
    assert (gw.cash, gw.unsettled) == (4000.0, 1000.0)


def test_the_id_symbol_must_equal_the_request_symbol():
    gw, _ = _gw()
    gw.on_bar(_k(0), {"B": _bar(100.0), "BF-B": _bar(100.0)})
    other = make_client_order_id(NS, "entry", DAY, "BF-B", 1)
    with pytest.raises(OrderRejected, match="another symbol"):
        gw.send_order(OrderRequest(other, "B", OrderSide.BUY, 1, "market", "day"))


def test_a_side_given_as_a_plain_string_is_refused():
    with pytest.raises(ValueError, match="OrderSide"):
        OrderRequest(_cid("entry"), "NVDA", "buy", 1, "market", "day")  # type: ignore[arg-type]


def test_slippage_cannot_reach_100_percent():
    with pytest.raises(ValueError, match="slippage"):
        SimGateway(5000.0, "cash", 10_000.0, parse_client_order_id, CAL, FrozenClock(_k(1)), NS)


def test_changing_the_callers_bar_mapping_later_changes_nothing():
    gw, _ = _gw()
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    gw.send_order(_buy())
    bars = {"NVDA": _bar(100.0, 100.5, 99.5, 100.2)}
    gw.on_bar(_k(1), bars)  # the entry fills at 100 on this bar
    bars["NVDA"] = SimBar(float("nan"), float("inf"), -1.0, 0.0, -1.0)  # mutated after the call
    gw.send_order(_oco())  # checked against the entry bar, which must be the validated one
    assert {p.symbol: p.qty for p in gw.get_positions()} == {"NVDA": 10.0}


# ------------------------------------------------- F-251..F-253 (Codex review of 1261987)


def test_a_new_session_never_prices_protection_on_yesterdays_bar():
    gw, clock = _entered()  # 10 NVDA bought on 2026-03-02, bar low 99.5
    clock.advance(timedelta(days=1))
    gw.start_session(CAL.next_session(DAY))
    gw.send_order(_oco(stop=99.6))  # yesterday's low would hit this stop
    assert {p.symbol: p.qty for p in gw.get_positions()} == {"NVDA": 10.0}


def test_bars_outside_regular_hours_or_off_the_grid_are_refused():
    gw, _ = _gw()
    with pytest.raises(ValueError, match="regular hours"):
        gw.on_bar(T0 - timedelta(hours=5), {"NVDA": _bar(100.0)})  # 04:30 New York
    with pytest.raises(ValueError, match="regular hours"):
        gw.on_bar(T0 + timedelta(minutes=2), {"NVDA": _bar(100.0)})  # off the 5-minute grid
    with pytest.raises(ValueError, match="regular hours"):
        gw.on_bar(T0 + timedelta(minutes=390), {"NVDA": _bar(100.0)})  # 16:00, after the close
    gw.on_bar(T0 + timedelta(minutes=385), {"NVDA": _bar(100.0)})  # 15:55, the last bar


def test_an_implausible_price_is_refused_before_it_can_overflow_accounting():
    gw, _ = _entered()
    sell = gw.send_order(OrderRequest(_cid("flatten"), "NVDA", OrderSide.SELL, 10, "market", "day"))
    huge = 1e308
    with pytest.raises(ValueError, match="implausibly large"):
        gw.on_bar(_k(2), {"NVDA": SimBar(huge, huge, huge, huge, 1000.0)})
    assert gw.lookup_order(sell.client_order_id).status is BrokerOrderStatus.ACCEPTED
    assert {p.symbol: p.qty for p in gw.get_positions()} == {"NVDA": 10.0}
    assert math.isfinite(gw.cash)
    assert math.isfinite(gw.unsettled)


@pytest.mark.parametrize("model", MODELS)
def test_quantities_that_could_overflow_accounting_are_refused(model):
    """F-261 (Codex, 01c053c): 10**302 shares at 1e-300 cost $100 but overflow on any sale."""
    gw, _ = _gw(model)
    gw.on_bar(_k(0), {"NVDA": _bar(1.0)})
    huge = OrderRequest(_cid("entry"), "NVDA", OrderSide.BUY, 10**302, "market", "day")
    with pytest.raises(OrderRejected, match="implausibly large"):
        gw.send_order(huge)
    assert gw.list_orders(status="all", after=None) == ()
    assert math.isfinite(gw.get_account_snapshot().equity)


def test_protection_prices_are_bounded_like_bar_prices():
    """F-271 (Codex, c18179e): an OCO at 1e308 used to fill and overflow settlement."""
    gw, _ = _entered()
    with pytest.raises(OrderRejected, match="implausible"):
        gw.send_order(_oco(target=1.1e308, stop=1e308))
    with pytest.raises(ValueError, match="finite"):
        _oco(target=float("inf"), stop=99.0)  # refused by the gateway contract itself
    assert math.isfinite(gw.get_account_snapshot().equity)


def test_a_sub_cent_fraction_price_is_refused():
    """F-281 (Codex, edd1588): a 1e-320 entry made the snapshot's P&L ratio overflow."""
    gw, _ = _gw()
    with pytest.raises(ValueError, match="implausibly small"):
        gw.on_bar(_k(0), {"NVDA": _bar(1e-320)})
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    gw.send_order(_buy())
    gw.on_bar(_k(1), {"NVDA": _bar(100.0)})
    with pytest.raises(OrderRejected, match="implausible"):
        gw.send_order(_oco(target=102.0, stop=1e-9))


def test_an_entry_without_a_bar_on_its_fill_bar_expires():
    """intraday_execution.md 9.7 (F-355): parity with the backtests' missing_fill_bar."""
    gw, _ = _gw()
    gw.on_bar(_k(0), {"NVDA": _bar(100.0), "AMD": _bar(50.0)})
    sent = gw.send_order(_buy(5))
    gw.on_bar(_k(1), {"AMD": _bar(50.0)})  # no NVDA bar at k+1
    gw.on_bar(_k(2), {"NVDA": _bar(100.0)})
    order = gw.lookup_order(sent.client_order_id)
    assert (order.status, order.filled_qty) == (BrokerOrderStatus.EXPIRED, 0)
    assert gw.get_positions() == ()


# ------------------------------------------------------------------ ADR-019 limit-on-open entries


def _loo(qty=10, limit=101.0, symbol="NVDA", attempt=1):
    return OrderRequest(
        _cid("entry", symbol, attempt), symbol, OrderSide.BUY, qty, "limit", "opg",
        limit_price=limit,
    )  # fmt: skip


def test_limit_on_open_is_accepted_cold_and_reserves_qty_times_limit():
    gw, _ = _gw(cash=5000.0)  # no bar seen yet: a market buy would be refused
    with pytest.raises(OrderRejected, match="no price"):
        gw.send_order(_buy())
    gw.send_order(_loo(qty=10, limit=101.0))
    assert gw.get_account_snapshot().buying_power == pytest.approx(5000 - 1010.0)
    with pytest.raises(OrderRejected, match="buying power"):
        gw.send_order(_loo(qty=40, limit=101.0, symbol="AMD"))  # 4,040 > 3,990 left


@pytest.mark.parametrize(
    ("open_", "slip", "fills"),
    [(100.0, 0.0, True), (101.0, 0.0, True), (101.01, 0.0, False), (100.95, 10.0, False),
     (100.89, 10.0, True), (90.0, 0.0, True)],
)  # fmt: skip
def test_limit_on_open_fills_on_the_opening_bar_only_at_or_below_the_limit(open_, slip, fills):
    gw, _ = _gw(slip=slip)
    order = gw.send_order(_loo(qty=10, limit=101.0))
    gw.on_bar(_k(0), {"NVDA": _bar(open_, max(open_, 102.0), min(open_, 89.0), open_)})
    view = gw.lookup_order(order.client_order_id)
    assert view is not None
    if fills:
        assert view.status is BrokerOrderStatus.FILLED
        assert view.filled_qty == 10  # full size, never resized
        assert view.filled_avg_price == pytest.approx(open_ * (1 + slip / 10_000))
    else:
        assert view.status is BrokerOrderStatus.EXPIRED  # entry_over_risk_cap
        assert gw.get_positions() == ()
        assert gw.cash == pytest.approx(5000.0)
    assert gw.get_account_snapshot().buying_power == pytest.approx(gw.cash)  # reservation freed


def test_limit_on_open_expires_without_an_opening_bar():
    gw, _ = _gw()
    a = gw.send_order(_loo(symbol="NVDA"))
    b = gw.send_order(_loo(symbol="AMD"))
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})  # AMD has no opening bar
    assert gw.lookup_order(b.client_order_id).status is BrokerOrderStatus.EXPIRED
    assert gw.lookup_order(a.client_order_id).status is BrokerOrderStatus.FILLED
    gw2, _ = _gw()
    c = gw2.send_order(_loo())
    gw2.on_bar(_k(1), {"NVDA": _bar(100.0)})  # the feed starts after the open
    assert gw2.lookup_order(c.client_order_id).status is BrokerOrderStatus.EXPIRED
    assert gw2.get_positions() == ()


def test_limit_on_open_after_the_first_bar_is_refused():
    gw, _ = _gw()
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    with pytest.raises(OrderRejected, match="before the session's first bar"):
        gw.send_order(_loo())


def test_limit_on_open_works_after_a_session_change_and_old_ones_expire():
    gw, _ = _gw()
    old = gw.send_order(_loo(attempt=1))
    gw.request_cancel(old.broker_order_id)
    pending = gw.send_order(_loo(attempt=2))
    nxt = CAL.next_session(DAY)
    gw.start_session(nxt)  # an unfilled opg order never carries over
    assert gw.lookup_order(pending.client_order_id).status is BrokerOrderStatus.EXPIRED
    assert gw.get_account_snapshot().buying_power == pytest.approx(5000.0)


def test_other_limit_orders_are_still_refused():
    gw, _ = _gw()
    gw.on_bar(_k(0), {"NVDA": _bar(100.0)})
    day_limit = OrderRequest(_cid("entry"), "NVDA", OrderSide.BUY, 1, "limit", "day",
                             limit_price=100.0)  # fmt: skip
    with pytest.raises(OrderRejected, match="limit-on-open"):
        gw.send_order(day_limit)
    gw2, _ = _gw()
    sell_opg = OrderRequest(_cid("flatten"), "NVDA", OrderSide.SELL, 1, "limit", "opg",
                            limit_price=100.0)  # fmt: skip
    with pytest.raises(OrderRejected, match="limit-on-open"):
        gw2.send_order(sell_opg)


def test_a_limit_on_open_fill_is_protected_like_a_market_fill():
    gw, _ = _gw()
    gw.send_order(_loo(qty=10, limit=101.0))
    gw.on_bar(_k(0), {"NVDA": _bar(100.0, 100.5, 99.5, 100.2)})
    gw.send_order(_oco(stop=99.6))  # live on the entry bar, no gap test, as for market entries
    assert gw.get_positions() == ()


def test_market_and_limit_on_open_buys_fill_in_the_order_they_were_sent():
    """F-991: a market buy sent first is filled first; the later limit-on-open buy that the cash
    no longer covers is rejected (and the reverse when the limit-on-open buy is sent first)."""
    for first_market, filled, rejected in ((True, "NVDA", "AMD"), (False, "AMD", "NVDA")):
        clock = FrozenClock(_k(1))
        gw = SimGateway(1000.0, "unrestricted", 0.0, parse_client_order_id, CAL, clock, NS)
        gw.start_session(DAY)
        gw.on_bar(_k(77), {"NVDA": _bar(100.0)})  # yesterday's close prices the market buy
        nxt = CAL.next_session(DAY)
        gw.start_session(nxt)
        mkt = OrderRequest(make_client_order_id(NS, "entry", nxt, "NVDA", 1), "NVDA",
                           OrderSide.BUY, 5, "market", "day")  # fmt: skip
        loo = OrderRequest(make_client_order_id(NS, "entry", nxt, "AMD", 1), "AMD",
                           OrderSide.BUY, 5, "limit", "opg", limit_price=100.0)  # fmt: skip
        for req in (mkt, loo) if first_market else (loo, mkt):
            gw.send_order(req)
        opening = CAL.session_open(nxt)
        gw.on_bar(opening, {"NVDA": _bar(150.0), "AMD": _bar(100.0)})
        status = {o.symbol: o.status for o in gw.list_orders(status="all", after=None)}
        assert status[filled] is BrokerOrderStatus.FILLED
        assert status[rejected] is BrokerOrderStatus.REJECTED
