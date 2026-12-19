"""Safety invariants of the PAPER-only periodic rebalancer executor (#287). Fake gateway only.

* SIM / scanner / backtest / disabled submission / live flags never reach the gateway.
* Constraints above ``semiedge.safety.limits`` ceilings are refused (owner approval, #286).
* Sells go first; buys wait until every sell is final and are capped by the cash then available.
* A rerun never sends a second order for a symbol of the same rebalance date (deterministic
  client ids, ledger before send, duplicate-id adoption); partial fills are recorded, not chased.
* Unknown outcomes, unmappable states, position mismatches, stale quotes, unknown positions,
  a closed market and a blocked account all fail closed.
* Every order is a market ``day`` order with ``extended_hours=False`` and a client id <= 48 chars.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from rebalance_support import (
    DECISION,
    FEES,
    NOW,
    PRICES,
    STATIC_EW_TARGETS,
    STRATEGY,
    FakeGateway,
    Flags,
    asset,
    constraints,
    fixture_constraints,
    job,
)
from semiedge.broker.account import BrokerError
from semiedge.broker.gateway import BrokerOrderStatus
from semiedge.config.settings import AppSettings
from semiedge.execution.client_ids import parse_rebalance_client_order_id, rebalance_namespace
from semiedge.execution.rebalancer import (
    RebalanceExecutor,
    RebalanceInputError,
    RebalanceReport,
    RetryPolicy,
    SubmissionSettings,
)
from semiedge.risk.types import OrderSide
from semiedge.safety.modes import SafetyViolation, TradingMode
from semiedge.state.rebalance_ledger import RebalanceLedger

pytestmark = pytest.mark.safety


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbid(*args: object, **kwargs: object) -> None:
        pytest.fail("rebalancer tests must never open a network connection")

    monkeypatch.setattr(socket, "socket", forbid)
    monkeypatch.setattr(socket, "create_connection", forbid)


@pytest.fixture
def ledger(tmp_path: Path) -> Iterator[RebalanceLedger]:
    store = RebalanceLedger(tmp_path / "state" / "rebalance.sqlite", now=NOW)
    yield store
    store.close()


class Harness:
    def __init__(self, gateway: FakeGateway, ledger: RebalanceLedger) -> None:
        self.gateway = gateway
        self.ledger = ledger
        self.flags: SubmissionSettings = Flags()
        self.sleeps: list[float] = []
        self.executor = self.build(ledger)

    def build(self, ledger: RebalanceLedger) -> RebalanceExecutor:
        return RebalanceExecutor(
            self.gateway,
            ledger,
            settings=lambda: self.flags,
            fee_schedule=FEES,
            sleep=self.sleeps.append,
            retry=RetryPolicy(max_attempts=4, base_delay_seconds=1.0, max_delay_seconds=8.0),
        )

    def run(self, **kwargs: object) -> RebalanceReport:
        return self.executor.run(job(**kwargs), now=NOW)  # type: ignore[arg-type]


def harness(ledger: RebalanceLedger, **gateway_kwargs: object) -> Harness:
    return Harness(FakeGateway(**gateway_kwargs), ledger)  # type: ignore[arg-type]


# ------------------------------------------------------------------ mode and limit gates


@pytest.mark.parametrize(
    "flags",
    [
        Flags(TradingMode.SIM, enable_order_submission=False),
        Flags(TradingMode.SIM, enable_order_submission=True),
        Flags(TradingMode.SCANNER, enable_order_submission=False),
        Flags(TradingMode.BACKTEST, enable_order_submission=False),
        Flags(TradingMode.PAPER, enable_order_submission=False),
        Flags(TradingMode.PAPER, enable_order_submission=True, allow_live_trading=True),
        Flags(TradingMode.LIVE, enable_order_submission=True),
    ],
)
def test_only_enabled_paper_mode_may_submit_and_nothing_else_touches_the_gateway(
    ledger: RebalanceLedger, flags: Flags
) -> None:
    h = harness(ledger)
    h.flags = flags
    with pytest.raises(SafetyViolation):
        h.run()
    assert h.gateway.calls == []
    assert ledger.orders_for(STRATEGY, DECISION) == ()


def test_sim_app_settings_never_submit(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    h.flags = AppSettings(_env_file=None, TRADING_MODE="sim")  # type: ignore[call-arg]
    with pytest.raises(SafetyViolation, match="disabled"):
        h.run()
    assert h.gateway.calls == []
    with pytest.raises(SafetyViolation, match="only valid with TRADING_MODE=paper"):
        AppSettings(_env_file=None, TRADING_MODE="sim", ENABLE_ORDER_SUBMISSION="true")  # type: ignore[call-arg]


def test_factor_etf_v1_weights_wait_for_owner_approved_ceilings(ledger: RebalanceLedger) -> None:
    """1/3 per sleeve and 100 % gross exceed limits.py (25 % / 75 %): refused until #286."""
    h = harness(ledger)
    with pytest.raises(SafetyViolation, match="#286"):
        h.executor.run(job(STATIC_EW_TARGETS, limits=fixture_constraints()), now=NOW)
    assert h.gateway.calls == []


def test_settings_are_re_read_before_every_submission(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    reads = iter([Flags(), Flags(), Flags(TradingMode.PAPER, enable_order_submission=False)])
    h.executor = RebalanceExecutor(
        h.gateway, ledger, settings=lambda: next(reads), fee_schedule=FEES, sleep=h.sleeps.append
    )
    with pytest.raises(SafetyViolation):
        h.run()
    assert h.gateway.send_count() == 1  # disabled before the second order, before its ledger row
    assert len(ledger.orders_for(STRATEGY, DECISION)) == 1


# ------------------------------------------------------------------ the happy path


def test_full_cycle_from_cash_records_fills_and_slippage_then_completes(
    ledger: RebalanceLedger,
) -> None:
    h = harness(ledger)

    first = h.run()
    assert first.status == "in_progress"
    assert len(first.submitted) == 3
    assert {o.symbol for o in first.orders} == {"QUAL", "VLUE", "MTUM"}
    assert all(o.status == "accepted" for o in first.orders)
    for sent in h.gateway.sent:
        assert (sent.order_type, sent.time_in_force, sent.extended_hours) == (
            "market",
            "day",
            False,
        )
        assert len(sent.client_order_id) <= 48
        parsed = parse_rebalance_client_order_id(sent.client_order_id)
        assert parsed is not None
        assert parsed.namespace == rebalance_namespace(STRATEGY)
        assert parsed.rebalance_date == DECISION
        assert parsed.side is OrderSide.BUY

    h.gateway.fill_all({"QUAL": 180.18, "VLUE": 110.0, "MTUM": 199.80})
    second = h.run()
    assert second.status == "complete"
    assert second.submitted == ()
    assert all(o.status == "filled" for o in second.orders)
    log = {row.symbol: row for row in ledger.slippage_log()}
    assert set(log) == {"QUAL", "VLUE", "MTUM"}
    assert log["QUAL"].slippage_bps == pytest.approx(10.0)
    assert log["VLUE"].slippage_bps == pytest.approx(0.0, abs=1e-9)
    assert log["MTUM"].slippage_bps == pytest.approx(-10.0)
    assert log["QUAL"].reference_price == PRICES["QUAL"]
    assert log["QUAL"].intended_notional is not None
    assert log["QUAL"].intended_qty is None
    assert log["QUAL"].est_sec_fee == 0.0
    assert log["QUAL"].est_cat_fee > 0
    assert log["QUAL"].fee_schedule == "test-2026"
    assert log["QUAL"].filled_at == NOW

    third = h.run()  # rerun after completion: nothing new, no duplicate slippage
    assert third.status == "complete"
    assert third.submitted == ()
    assert len(ledger.slippage_log()) == 3
    assert h.gateway.send_count() == 3


def test_sells_go_first_and_buys_are_capped_by_cash_after_sells_fill(
    ledger: RebalanceLedger,
) -> None:
    # Over target in QUAL, an unwanted SHY sleeve, almost no cash.
    held = {"QUAL": Decimal("10"), "SHY": Decimal("20"), "VLUE": Decimal("2")}
    h = harness(ledger, cash=20.0, positions=held)

    first = h.run()
    assert {(o.symbol, o.side) for o in first.orders} == {
        ("QUAL", OrderSide.SELL),
        ("SHY", OrderSide.SELL),
    }
    assert first.plan is not None
    assert first.plan.buys
    assert first.status == "in_progress"

    h.gateway.fill(
        first.submitted[0],
        PRICES[first.orders[0].symbol],
        qty=Decimal("1"),
        status=BrokerOrderStatus.PARTIALLY_FILLED,
    )
    second = h.run()  # one sell still open: no buys, nothing new
    assert second.submitted == ()
    assert second.status == "in_progress"
    assert h.gateway.send_count() == 2

    h.gateway.fill_all()
    cash_after_sells = h.gateway.cash
    third = h.run()
    buys = [o for o in third.orders if o.side is OrderSide.BUY]
    assert {o.symbol for o in buys} == {"MTUM", "VLUE"}  # QUAL/SHY already traded today
    spent = sum(float(o.notional or 0) for o in buys)
    assert spent <= cash_after_sells * 1.0 + 1e-9
    assert third.status == "in_progress"
    sells = [o for o in third.orders if o.side is OrderSide.SELL]
    assert all(o.status == "filled" for o in sells)
    assert {r.symbol for r in ledger.slippage_log()} == {"QUAL", "SHY"}
    sell_log = next(r for r in ledger.slippage_log() if r.symbol == "SHY")
    assert sell_log.intended_qty == Decimal("20")
    assert sell_log.est_sec_fee > 0


# ------------------------------------------------------------------ idempotency


def test_immediate_rerun_never_double_submits(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    first = h.run()
    second = h.run()
    assert second.submitted == ()
    assert h.gateway.send_count() == len(first.submitted) == 3
    assert {s.reason for s in second.plan.skipped} >= {"already_traded_this_rebalance"}  # type: ignore[union-attr]


def test_partial_fill_is_recorded_and_the_remainder_is_not_chased(
    ledger: RebalanceLedger,
) -> None:
    h = harness(ledger)
    first = h.run()
    mtum = next(o for o in first.orders if o.symbol == "MTUM")
    h.gateway.fill(
        mtum.client_order_id, 200.0, qty=Decimal("1.25"), status=BrokerOrderStatus.PARTIALLY_FILLED
    )

    mid = h.run()  # the partial fill is recorded; the open order is not resent
    assert mid.submitted == ()
    assert mid.status == "in_progress"
    partial = ledger.order(mtum.client_order_id)
    assert partial is not None
    assert partial.status == "partially_filled"
    assert partial.filled_qty == Decimal("1.25")
    assert ledger.slippage_log() == ()  # logged once the order is final

    # The day order expires with only part filled; the others fill completely.
    h.gateway.set_status(mtum.client_order_id, BrokerOrderStatus.EXPIRED)
    for cid, order in h.gateway.orders.items():
        if order.symbol != "MTUM":
            h.gateway.fill(cid, PRICES[order.symbol])
    final = h.run()
    expired = ledger.order(mtum.client_order_id)
    assert expired is not None
    assert expired.status == "expired"
    assert expired.filled_qty == Decimal("1.25")
    assert final.submitted == ()  # MTUM is still under target but already traded this rebalance
    assert final.status == "complete"
    assert h.gateway.send_count() == 3
    log = {r.symbol: r for r in ledger.slippage_log()}
    assert log["MTUM"].final_status == "expired"
    assert log["MTUM"].filled_qty == Decimal("1.25")
    assert h.run().submitted == ()  # and stays idempotent


def test_wiped_ledger_rerun_adopts_the_existing_broker_order_instead_of_resending(
    ledger: RebalanceLedger, tmp_path: Path
) -> None:
    h = harness(ledger)
    h.run()
    assert len(h.gateway.orders) == 3

    fresh = RebalanceLedger(tmp_path / "wiped" / "rebalance.sqlite", now=NOW)
    try:
        h2 = Harness(h.gateway, fresh)
        report = h2.run()
        assert len(h.gateway.orders) == 3  # the broker refused every duplicate client id
        assert report.status == "in_progress"
        assert {o.status for o in report.orders} == {"accepted"}
        assert {o.broker_order_id for o in report.orders} == {"b-1", "b-2", "b-3"}
        for row in report.orders:
            assert [e[0] for e in fresh.events(row.client_order_id)] == [
                "begin_submit",
                "mark_unknown",
                "broker_state",
            ]
    finally:
        fresh.close()


# ------------------------------------------------------------------ fail closed


def test_unknown_outcome_blocks_and_is_never_resent(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    h.gateway.unknown_next_send = "lost"
    first = h.run()
    assert first.status == "blocked"
    assert first.block_reasons[0].startswith("unknown_order:")
    assert h.gateway.send_count() == 1  # stopped after the first unknown outcome

    second = h.run()  # lookup says 404: stays unknown, still blocked, nothing resent
    assert second.status == "blocked"
    assert h.gateway.send_count() == 1
    unknown = ledger.order(first.submitted[0])
    assert unknown is not None
    assert unknown.status == "unknown"


def test_unknown_outcome_that_did_reach_the_broker_is_adopted_on_rerun(
    ledger: RebalanceLedger,
) -> None:
    h = harness(ledger)
    h.gateway.unknown_next_send = "created"
    assert h.run().status == "blocked"
    second = h.run()
    assert second.status == "in_progress"
    assert h.gateway.send_count() == 3  # 1 unknown + the 2 remaining buys; never a duplicate
    assert len(h.gateway.orders) == 3


def test_rate_limits_back_off_boundedly_then_succeed(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    h.gateway.rate_limit_sends = 2
    report = h.run()
    assert h.sleeps == [1.0, 2.0]
    assert report.status == "in_progress"
    assert len(h.gateway.orders) == 3


def test_exhausted_rate_limit_marks_unknown_and_blocks(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    h.gateway.rate_limit_sends = 99
    report = h.run()
    assert h.sleeps == [1.0, 2.0, 4.0]  # 4 attempts, bounded
    assert report.status == "blocked"
    assert ledger.order(report.submitted[0]).status == "unknown"  # type: ignore[union-attr]
    assert h.gateway.orders == {}


def test_lookup_failure_blocks_before_any_new_order(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    h.run()
    h.gateway.lookup_error = BrokerError("GET /orders failed (ConnectionError)")
    report = h.run()
    assert report.status == "blocked"
    assert all(r.startswith("lookup_failed:") for r in report.block_reasons)
    assert h.gateway.send_count() == 3


def test_rejected_order_is_recorded_and_not_retried(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    h.gateway.reject_next_send = "insufficient buying power\x07<script>"
    first = h.run()
    rejected = ledger.order(first.submitted[0])
    assert rejected is not None
    assert rejected.status == "rejected"
    assert rejected.last_error is not None
    assert "\x07" not in rejected.last_error
    assert first.status == "in_progress"
    h.gateway.fill_all()
    second = h.run()
    assert second.submitted == ()
    assert second.status == "complete"
    assert h.gateway.send_count() == 3


def test_unmappable_broker_state_blocks(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    first = h.run()
    h.gateway.set_status(first.submitted[0], BrokerOrderStatus.REPLACED)
    report = h.run()
    assert report.status == "blocked"
    assert report.block_reasons[0].startswith("untrusted_broker_state:")


def test_position_that_does_not_match_recorded_fills_blocks(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    h.run()
    h.gateway.fill_all()
    h.gateway.positions["QUAL"] += Decimal("1")  # someone traded outside the rebalancer
    report = h.run()
    assert report.status == "blocked"
    assert any(r.startswith("position_mismatch:QUAL") for r in report.block_reasons)


def test_market_closed_and_blocked_account_send_nothing(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    h.gateway.market_open = False
    h.gateway.trading_blocked = True
    report = h.run()
    assert report.status == "blocked"
    assert set(report.block_reasons) == {"market_closed", "account_blocked:trading_blocked"}
    assert h.gateway.send_count() == 0


def test_unknown_positions_and_shorts_fail_closed(ledger: RebalanceLedger) -> None:
    h = harness(ledger, positions={"SPY": Decimal(3)}, marks=dict(PRICES, SPY=600.0))
    with pytest.raises(RebalanceInputError) as info:
        h.run()
    assert info.value.code == "unknown_position"

    h2 = harness(ledger, positions={"QUAL": Decimal(3)})
    h2.gateway.short_symbol = "QUAL"
    with pytest.raises(RebalanceInputError) as short:
        h2.run()
    assert short.value.code == "short_position"
    assert h.gateway.send_count() == h2.gateway.send_count() == 0


def test_stale_quotes_fail_closed(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    with pytest.raises(RebalanceInputError) as info:
        h.executor.run(job(), now=NOW + timedelta(minutes=30))
    assert info.value.code == "stale_quote"
    assert h.gateway.send_count() == 0


def test_runtime_asset_flags_are_read_every_run_and_drive_whole_share_fallback(
    ledger: RebalanceLedger,
) -> None:
    h = harness(ledger)
    h.gateway.assets["VLUE"] = asset("VLUE", fractionable=False)
    report = h.run()
    assert sum(1 for c in h.gateway.calls if c.startswith("read_asset:")) == 4
    vlue = next(o for o in report.orders if o.symbol == "VLUE")
    assert vlue.notional is None
    assert vlue.qty == Decimal(11)
    assert vlue.fractional is False
    h.run()
    assert sum(1 for c in h.gateway.calls if c.startswith("read_asset:")) == 8


def test_cash_shortfall_caps_buys_at_available_cash(ledger: RebalanceLedger) -> None:
    h = harness(ledger, cash=300.0, positions={"QUAL": Decimal("20")})  # QUAL 92 % of equity
    limits = constraints(max_position_pct=0.25, cash_buffer_pct=0.0)
    first = h.executor.run(job(limits=limits), now=NOW)
    assert [o.side for o in first.orders] == [OrderSide.SELL]
    h.gateway.fill_all()
    second = h.executor.run(job(limits=limits), now=NOW)
    buys = [o for o in second.orders if o.side is OrderSide.BUY]
    assert sum(float(o.notional or 0) for o in buys) <= h.gateway.cash + 1e-9


def test_gateway_safety_violation_marks_the_order_unknown_and_propagates(
    ledger: RebalanceLedger,
) -> None:
    h = harness(ledger)

    def refuse(order_request: object) -> object:
        raise SafetyViolation("adapter re-check: order submission disabled")

    h.gateway.send_fractional_order = refuse  # type: ignore[assignment,method-assign]
    with pytest.raises(SafetyViolation, match="adapter re-check"):
        h.run()
    (row,) = ledger.orders_for(STRATEGY, DECISION)
    assert row.status == "unknown"  # looked up before anything else on the next run
    assert row.last_error == "safety_violation"


@pytest.mark.parametrize("lookup", ["absent", "error"])
def test_duplicate_id_whose_lookup_fails_blocks_without_resending(
    ledger: RebalanceLedger, lookup: str
) -> None:
    h = harness(ledger)
    h.run()
    fresh = RebalanceLedger(ledger.path.parent / "wiped" / "rebalance.sqlite", now=NOW)
    try:
        if lookup == "absent":
            h.gateway.lookup_fractional_order = lambda cid: None  # type: ignore[assignment,method-assign]
        else:
            h.gateway.lookup_error = BrokerError("GET /orders failed (Timeout)")
        report = Harness(h.gateway, fresh).run()
        assert report.status == "blocked"
        prefix = "unknown_order:" if lookup == "absent" else "lookup_failed:"
        assert report.block_reasons[0].startswith(prefix)
        assert len(h.gateway.orders) == 3  # still exactly one broker order per symbol
        assert [o.status for o in report.orders] == ["unknown"]
    finally:
        fresh.close()


def test_malformed_targets_are_refused_before_any_broker_call(ledger: RebalanceLedger) -> None:
    h = harness(ledger)
    with pytest.raises(RebalanceInputError) as info:
        h.executor.run(job({"qual": 0.25}), now=NOW)
    assert info.value.code == "invalid_targets"
    assert h.gateway.calls == []
