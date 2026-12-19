"""The rebalance ledger (#287): append-only audit, forward-only status, one order per symbol."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from semiedge.risk.types import OrderSide
from semiedge.state.rebalance_ledger import (
    NewRebalanceOrder,
    RebalanceLedger,
    SlippageEntry,
)
from semiedge.state.store import StateStore, StateStoreError

pytestmark = pytest.mark.integration

T0 = datetime(2027, 1, 4, 14, 35, tzinfo=UTC)
DAY = date(2026, 12, 31)
CID = "se1-0123abcd-rb-20261231-QUAL-1"


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "state" / "rebalance.sqlite"


@pytest.fixture
def ledger(path: Path) -> Iterator[RebalanceLedger]:
    store = RebalanceLedger(path, now=T0)
    yield store
    store.close()


def new_order(**overrides: object) -> NewRebalanceOrder:
    fields: dict[str, object] = {
        "client_order_id": CID,
        "strategy": "factor_etf_v1",
        "rebalance_date": DAY,
        "symbol": "QUAL",
        "side": OrderSide.BUY,
        "qty": None,
        "notional": Decimal("1250.00"),
        "fractional": True,
        "reference_price": 180.0,
        "reference_source": "mid",
        "reference_as_of": T0 - timedelta(minutes=1),
        "position_qty_before": Decimal("0"),
    }
    fields.update(overrides)
    return NewRebalanceOrder(**fields)  # type: ignore[arg-type]


def observe(ledger: RebalanceLedger, status: str, filled: str, price: float | None) -> None:
    ledger.record_broker_state(
        CID,
        status=status,  # type: ignore[arg-type]
        broker_order_id="b-1",
        broker_status=status,
        filled_qty=Decimal(filled),
        filled_avg_price=price,
        broker_updated_at=T0,
        now=T0,
    )


def slippage(**overrides: object) -> SlippageEntry:
    fields: dict[str, object] = {
        "client_order_id": CID,
        "strategy": "factor_etf_v1",
        "rebalance_date": DAY,
        "symbol": "QUAL",
        "side": OrderSide.BUY,
        "intended_qty": None,
        "intended_notional": Decimal("1250.00"),
        "reference_price": 180.0,
        "reference_source": "mid",
        "reference_as_of": T0 - timedelta(minutes=1),
        "filled_qty": Decimal("6.9375"),
        "fill_price": 180.18,
        "slippage_bps": 10.0,
        "final_status": "filled",
        "filled_at": T0,
        "est_sec_fee": 0.0,
        "est_taf_fee": 0.0,
        "est_cat_fee": 0.00002,
        "fee_schedule": "test-2026",
    }
    fields.update(overrides)
    return SlippageEntry(**fields)  # type: ignore[arg-type]


def test_begin_submit_commits_before_the_broker_call_and_reopens(path: Path) -> None:
    with RebalanceLedger(path, now=T0) as ledger:
        record = ledger.begin_submit(new_order(), now=T0)
        assert record.status == "submitting"
        assert record.filled_qty == 0
        store_id = ledger.store_id
    with RebalanceLedger(path, now=T0 + timedelta(hours=1)) as reopened:
        assert reopened.store_id == store_id
        assert reopened.order(CID) == record
        assert reopened.orders_for("factor_etf_v1", DAY) == (record,)
        assert reopened.events(CID) == (("begin_submit", None, "submitting"),)


def test_one_order_per_symbol_per_rebalance(ledger: RebalanceLedger) -> None:
    ledger.begin_submit(new_order(), now=T0)
    for clash in (
        new_order(),
        new_order(
            client_order_id="se1-0123abcd-rs-20261231-QUAL-1",
            side=OrderSide.SELL,
            qty=Decimal(1),
            notional=None,
        ),
    ):
        with pytest.raises(StateStoreError, match="already_recorded"):
            ledger.begin_submit(clash, now=T0)
    other_day = new_order(
        client_order_id="se1-0123abcd-rb-20270331-QUAL-1", rebalance_date=date(2027, 3, 31)
    )
    ledger.begin_submit(other_day, now=T0)


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"qty": Decimal(1)}, "exactly one"),
        ({"side": OrderSide.SELL}, "BUY only"),
        ({"side": "buy"}, "OrderSide"),
        ({"client_order_id": "x" * 49}, "client_order_id"),
        ({"strategy": "Factor"}, "strategy"),
        ({"symbol": "qual"}, "symbol"),
        ({"reference_price": 0.0}, "reference_price"),
        ({"reference_source": "vwap"}, "reference_source"),
        ({"reference_as_of": datetime(2027, 1, 4)}, "timezone"),  # noqa: DTZ001
        ({"notional": Decimal("-1")}, "notional"),
        ({"position_qty_before": Decimal("-1")}, "position_qty_before"),
        ({"rebalance_date": T0}, "date"),
    ],
)
def test_invalid_orders_are_refused(
    ledger: RebalanceLedger, overrides: dict[str, object], match: str
) -> None:
    with pytest.raises(StateStoreError, match=match):
        ledger.begin_submit(new_order(**overrides), now=T0)
    assert ledger.orders_for("factor_etf_v1", DAY) == ()


def test_status_moves_forward_only_with_monotonic_fills(ledger: RebalanceLedger) -> None:
    ledger.begin_submit(new_order(qty=Decimal(5), notional=None), now=T0)
    observe(ledger, "accepted", "0", None)
    observe(ledger, "partially_filled", "2", 180.0)
    with pytest.raises(StateStoreError, match="decreased"):
        observe(ledger, "partially_filled", "1", 180.0)
    with pytest.raises(StateStoreError, match="illegal transition"):
        observe(ledger, "accepted", "2", 180.0)
    with pytest.raises(StateStoreError, match="exceeds"):
        observe(ledger, "filled", "6", 180.0)
    observe(ledger, "filled", "5", 180.1)
    observe(ledger, "filled", "5", 180.1)  # identical re-observation: no-op
    with pytest.raises(StateStoreError, match="cannot change"):
        observe(ledger, "filled", "5", 180.2)
    with pytest.raises(StateStoreError, match="broker_order_id changed"):
        ledger.record_broker_state(
            CID,
            status="filled",
            broker_order_id="b-2",
            broker_status="filled",
            filled_qty=Decimal(5),
            filled_avg_price=180.1,
            broker_updated_at=T0,
            now=T0,
        )
    assert [e[0] for e in ledger.events(CID)] == [
        "begin_submit",
        "broker_state",
        "broker_state",
        "broker_state",
    ]
    final = ledger.order(CID)
    assert final is not None
    assert final.is_terminal
    assert final.broker_updated_at == T0


def test_unknown_and_rejected_marks(ledger: RebalanceLedger) -> None:
    ledger.begin_submit(new_order(), now=T0)
    ledger.mark_unknown(CID, error="timeout", now=T0)
    ledger.mark_unknown(CID, error="lookup_absent", now=T0)  # logs; stays unknown
    with pytest.raises(StateStoreError, match="illegal transition"):
        ledger.mark_rejected(CID, error="late", now=T0)
    observe(ledger, "accepted", "0", None)
    with pytest.raises(StateStoreError, match="illegal transition"):
        ledger.mark_unknown(CID, error="x", now=T0)
    with pytest.raises(StateStoreError, match="not a broker-reported"):
        observe(ledger, "submitting", "0", None)
    with pytest.raises(StateStoreError, match="unknown rebalance order"):
        ledger.mark_unknown("se1-0123abcd-rb-20261231-VLUE-1", error="x", now=T0)


def test_slippage_is_append_only_and_idempotent(ledger: RebalanceLedger) -> None:
    ledger.begin_submit(new_order(), now=T0)
    with pytest.raises(StateStoreError, match="unknown rebalance order"):
        ledger.record_slippage(slippage(client_order_id="se1-0123abcd-rb-20261231-MTUM-1"), now=T0)
    assert ledger.record_slippage(slippage(), now=T0) is True
    assert ledger.record_slippage(slippage(), now=T0 + timedelta(hours=1)) is False
    with pytest.raises(StateStoreError, match="different values"):
        ledger.record_slippage(slippage(fill_price=181.0), now=T0)
    assert ledger.slippage_log() == (slippage(),)
    for bad in (
        {"final_status": "rejected"},
        {"intended_qty": Decimal(1)},
        {"slippage_bps": float("nan")},
        {"est_sec_fee": -0.01},
        {"filled_qty": Decimal(0)},
    ):
        with pytest.raises(StateStoreError):
            ledger.record_slippage(replace(slippage(), **bad), now=T0)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE slippage_log SET fill_price = 1.0",
        "DELETE FROM slippage_log",
        "UPDATE rebalance_order_events SET event = 'x'",
        "DELETE FROM rebalance_order_events",
        "DELETE FROM rebalance_orders",
    ],
)
def test_triggers_enforce_append_only_tables(ledger: RebalanceLedger, path: Path, sql: str) -> None:
    ledger.begin_submit(new_order(), now=T0)
    ledger.record_slippage(slippage(), now=T0)
    conn = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match=r"append-only|never deleted"):
            conn.execute(sql)
    finally:
        conn.close()


def test_writer_lock_and_file_identity(tmp_path: Path, path: Path) -> None:
    with (
        RebalanceLedger(path, now=T0),
        pytest.raises(StateStoreError, match="writer_lock_held"),
    ):
        RebalanceLedger(path, now=T0)
    engine_db = tmp_path / "engine" / "state.sqlite"
    StateStore(engine_db, data_source="synthetic", now=T0).close()
    with pytest.raises(StateStoreError, match="not a SEMI-EDGE rebalance ledger"):
        RebalanceLedger(engine_db, now=T0)
    with pytest.raises(StateStoreError, match="timezone"):
        RebalanceLedger(tmp_path / "x" / "ledger.sqlite", now=datetime(2027, 1, 4))  # noqa: DTZ001
    closed = RebalanceLedger(tmp_path / "y" / "ledger.sqlite", now=T0)
    closed.close()
    with pytest.raises(StateStoreError, match="closed"):
        closed.orders_for("factor_etf_v1", DAY)


def test_schema_unique_constraint_holds_without_the_python_pre_check(
    ledger: RebalanceLedger, path: Path
) -> None:
    """F-1254: the DDL itself refuses a second order for one (strategy, date, symbol)."""
    ledger.begin_submit(new_order(), now=T0)
    conn = sqlite3.connect(path)
    try:
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            conn.execute(
                "INSERT INTO rebalance_orders (client_order_id, strategy, rebalance_date, symbol, "
                "side, qty, notional, fractional, order_type, time_in_force, reference_price, "
                "reference_source, reference_as_of, position_qty_before, status, filled_qty, "
                "created_at, updated_at) VALUES ('se1-0123abcd-rb-20261231-QUAL-2', "
                "'factor_etf_v1', '2026-12-31', 'QUAL', 'sell', '1', NULL, 1, 'market', 'day', "
                "180.0, 'mid', '2027-01-04T14:34:00+00:00', '0', 'submitting', '0', "
                "'2027-01-04T14:35:00+00:00', '2027-01-04T14:35:00+00:00')"
            )
    finally:
        conn.close()


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TRIGGER slippage_log_no_update",
        "DROP TRIGGER rebalance_orders_no_delete",
        "DROP TABLE slippage_log",
        "CREATE TABLE extra (x INTEGER)",
    ],
)
def test_reopen_refuses_a_ledger_whose_tables_or_triggers_changed(path: Path, sql: str) -> None:
    """F-1257 regression: on ffa4df9 a ledger without its append-only guards reopened."""
    RebalanceLedger(path, now=T0).close()
    conn = sqlite3.connect(path)
    try:
        conn.execute(sql)
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(StateStoreError, match=r"tables|triggers"):
        RebalanceLedger(path, now=T0)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("reference_as_of", "not-a-timestamp"),
        ("reference_as_of", "2027-01-04T14:34:00"),  # naive
        ("reference_price", "abc"),
        ("reference_price", -1.0),
        ("filled_avg_price", 0.0),
        ("rebalance_date", "2026-13-01"),
        ("reference_source", "vwap"),
        ("fractional", 2),
        ("qty", "1"),  # both qty and notional
    ],
)
def test_corrupt_order_rows_raise_state_store_error(
    ledger: RebalanceLedger, path: Path, column: str, value: object
) -> None:
    """F-1257 regression: corrupt rows raised raw ValueError or were cast through on ffa4df9."""
    ledger.begin_submit(new_order(), now=T0)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(f"UPDATE rebalance_orders SET {column} = ?", (value,))  # noqa: S608
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(StateStoreError):
        ledger.order(CID)


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("fill_price", "abc"),
        ("slippage_bps", "nan"),
        ("final_status", "rejected"),
        ("est_sec_fee", -1.0),
        ("filled_at", "yesterday"),
        ("intended_qty", "1"),  # both intended sizes
    ],
)
def test_corrupt_slippage_rows_raise_state_store_error(
    ledger: RebalanceLedger, path: Path, column: str, value: object
) -> None:
    ledger.begin_submit(new_order(), now=T0)
    ledger.record_slippage(slippage(), now=T0)
    conn = sqlite3.connect(path)
    try:  # bypass the append-only trigger to simulate on-disk corruption
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("DROP TRIGGER slippage_log_no_update")
        conn.execute(f"UPDATE slippage_log SET {column} = ?", (value,))  # noqa: S608
        conn.execute(
            "CREATE TRIGGER slippage_log_no_update BEFORE UPDATE ON slippage_log "
            "BEGIN SELECT RAISE(ABORT, 'slippage_log is append-only'); END"
        )
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(StateStoreError):
        ledger.slippage_log()
