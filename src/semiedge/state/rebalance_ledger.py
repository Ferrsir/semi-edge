# ruff: noqa: E501  (the schema SQL keeps one column per line with trailing comments)
"""Persistent order ledger and slippage log of the periodic paper rebalancer (#287).

A separate SQLite file (not the engine DB), so the spec-verbatim engine schema (migration 001,
``orders.qty INTEGER``, entry/protection kinds) and the whole-share invariants stay untouched.
It follows the :mod:`semiedge.state.store` patterns: one writer guarded by an OS lock
(``{db_dir}/rebalance.lock``), WAL + ``synchronous=FULL``, every write in one ``BEGIN
IMMEDIATE`` transaction, explicit ``now`` (no wall clock), strict decoding, fail closed.

* ``rebalance_orders``: one row per order, inserted in state ``submitting`` and committed
  **before** the broker call (the crash window becomes ``submitting``/``unknown``, looked up
  before anything else). ``UNIQUE (strategy, rebalance_date, symbol)``: at most one order per
  symbol per rebalance, so a rerun can never send a second one. Rows are never deleted; status
  moves forward only.
* ``rebalance_order_events``: append-only audit of every transition.
* ``slippage_log``: append-only, one row per order with a fill: intended reference price vs
  broker average fill price, signed slippage in bps (positive = cost) and estimated live
  regulatory fees (Alpaca paper charges none; recorded separately for calibration).

Append-only is enforced by triggers, not by convention.
"""

from __future__ import annotations

import math
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Final, Literal, cast, get_args

from semiedge.risk.types import OrderSide
from semiedge.state._lock import WriterLock
from semiedge.state._reader import (
    StateStoreError,
    _choice,
    _float,
    _opt_str,
    _parse_date,
    _parse_opt_ts,
    _parse_ts,
    date_text,
    ts_text,
)
from semiedge.state.migrations import split_statements

__all__ = [
    "LEDGER_LOCK_FILE_NAME",
    "TERMINAL_REBALANCE_STATUSES",
    "NewRebalanceOrder",
    "RebalanceLedger",
    "RebalanceOrderRecord",
    "RebalanceOrderStatus",
    "SlippageEntry",
]

RebalanceOrderStatus = Literal[
    "submitting",
    "unknown",
    "accepted",
    "partially_filled",
    "cancel_pending",
    "filled",
    "canceled",
    "expired",
    "rejected",
]
REBALANCE_STATUSES: Final[frozenset[str]] = frozenset(get_args(RebalanceOrderStatus))
TERMINAL_REBALANCE_STATUSES: Final[frozenset[str]] = frozenset(
    {"filled", "canceled", "expired", "rejected"}
)
_BROKER_STATES: Final = frozenset(
    {"accepted", "partially_filled", "cancel_pending", "filled", "canceled", "expired", "rejected"}
)
# Forward-only transitions. A self-transition of a non-terminal status updates fills; a
# terminal row accepts only an identical re-observation (a no-op, so reruns are idempotent).
_ALLOWED: Final[dict[str, frozenset[str]]] = {
    "submitting": frozenset({"unknown"} | _BROKER_STATES),
    "unknown": frozenset({"unknown"} | _BROKER_STATES),
    "accepted": _BROKER_STATES,
    "partially_filled": frozenset(
        {"partially_filled", "cancel_pending", "filled", "canceled", "expired"}
    ),
    "cancel_pending": frozenset({"cancel_pending", "filled", "canceled", "expired"}),
}
LEDGER_LOCK_FILE_NAME: Final = "rebalance.lock"
LEDGER_KIND: Final = "rebalance_ledger"
LEDGER_SCHEMA_VERSION: Final = 1
_STRATEGY: Final = re.compile(r"[a-z][a-z0-9_]{0,31}")
_SYMBOL: Final = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
_CLIENT_ID: Final = re.compile(r"[A-Za-z0-9._\-]{1,48}")
_DECIMAL_TEXT: Final = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_REFERENCE_SOURCES: Final = frozenset({"mid", "last", "open", "close"})
_SLIPPAGE_FINAL: Final = frozenset({"filled", "canceled", "expired"})
_MAX_TEXT: Final = 500

LEDGER_SCHEMA: Final = """CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);  -- kind, store_id, created_at
CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);

CREATE TABLE rebalance_orders (
  client_order_id TEXT PRIMARY KEY,
  strategy TEXT NOT NULL,
  rebalance_date TEXT NOT NULL,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
  qty TEXT,                                             -- decimal string; exactly one of qty/notional
  notional TEXT,                                        -- decimal string; BUY only
  fractional INTEGER NOT NULL CHECK (fractional IN (0, 1)),
  order_type TEXT NOT NULL CHECK (order_type = 'market'),
  time_in_force TEXT NOT NULL CHECK (time_in_force = 'day'),
  reference_price REAL NOT NULL CHECK (reference_price > 0),
  reference_source TEXT NOT NULL,
  reference_as_of TEXT NOT NULL,
  position_qty_before TEXT NOT NULL,                    -- broker qty when the order was planned
  status TEXT NOT NULL CHECK (status IN ('submitting', 'unknown', 'accepted', 'partially_filled', 'cancel_pending', 'filled', 'canceled', 'expired', 'rejected')),
  broker_order_id TEXT UNIQUE,
  filled_qty TEXT NOT NULL,
  filled_avg_price REAL CHECK (filled_avg_price IS NULL OR filled_avg_price > 0),
  broker_updated_at TEXT,                               -- broker timestamp of the last observation
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  last_error TEXT,
  UNIQUE (strategy, rebalance_date, symbol),
  CHECK ((qty IS NULL) <> (notional IS NULL)),
  CHECK (notional IS NULL OR side = 'buy'));

CREATE TABLE rebalance_order_events (
  id INTEGER PRIMARY KEY,
  client_order_id TEXT NOT NULL REFERENCES rebalance_orders,
  ts TEXT NOT NULL,
  event TEXT NOT NULL,
  from_status TEXT,
  to_status TEXT NOT NULL,
  broker_status TEXT,
  filled_qty TEXT,
  price REAL,
  detail TEXT);

CREATE TABLE slippage_log (
  id INTEGER PRIMARY KEY,
  client_order_id TEXT NOT NULL UNIQUE REFERENCES rebalance_orders,
  strategy TEXT NOT NULL,
  rebalance_date TEXT NOT NULL,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
  intended_qty TEXT,
  intended_notional TEXT,
  reference_price REAL NOT NULL CHECK (reference_price > 0),
  reference_source TEXT NOT NULL,
  reference_as_of TEXT NOT NULL,
  filled_qty TEXT NOT NULL,
  fill_price REAL NOT NULL CHECK (fill_price > 0),
  slippage_bps REAL NOT NULL,                           -- signed; positive = execution cost
  final_status TEXT NOT NULL CHECK (final_status IN ('filled', 'canceled', 'expired')),
  filled_at TEXT NOT NULL,
  est_sec_fee REAL NOT NULL CHECK (est_sec_fee >= 0),   -- estimated live fees; paper deducts none
  est_taf_fee REAL NOT NULL CHECK (est_taf_fee >= 0),
  est_cat_fee REAL NOT NULL CHECK (est_cat_fee >= 0),
  fee_schedule TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  CHECK ((intended_qty IS NULL) <> (intended_notional IS NULL)));

CREATE TRIGGER rebalance_orders_no_delete BEFORE DELETE ON rebalance_orders
BEGIN SELECT RAISE(ABORT, 'rebalance_orders rows are never deleted'); END;
CREATE TRIGGER rebalance_order_events_no_update BEFORE UPDATE ON rebalance_order_events
BEGIN SELECT RAISE(ABORT, 'rebalance_order_events is append-only'); END;
CREATE TRIGGER rebalance_order_events_no_delete BEFORE DELETE ON rebalance_order_events
BEGIN SELECT RAISE(ABORT, 'rebalance_order_events is append-only'); END;
CREATE TRIGGER slippage_log_no_update BEFORE UPDATE ON slippage_log
BEGIN SELECT RAISE(ABORT, 'slippage_log is append-only'); END;
CREATE TRIGGER slippage_log_no_delete BEFORE DELETE ON slippage_log
BEGIN SELECT RAISE(ABORT, 'slippage_log is append-only'); END;
"""


# ------------------------------------------------------------------ records


@dataclass(frozen=True, slots=True)
class NewRebalanceOrder:
    """An order the executor is about to send (inserted as ``submitting`` before the call)."""

    client_order_id: str
    strategy: str
    rebalance_date: date
    symbol: str
    side: OrderSide
    qty: Decimal | None
    notional: Decimal | None
    fractional: bool
    reference_price: float
    reference_source: str
    reference_as_of: datetime
    position_qty_before: Decimal


@dataclass(frozen=True, slots=True)
class RebalanceOrderRecord:
    client_order_id: str
    strategy: str
    rebalance_date: date
    symbol: str
    side: OrderSide
    qty: Decimal | None
    notional: Decimal | None
    fractional: bool
    reference_price: float
    reference_source: str
    reference_as_of: datetime
    position_qty_before: Decimal
    status: RebalanceOrderStatus
    broker_order_id: str | None
    filled_qty: Decimal
    filled_avg_price: float | None
    broker_updated_at: datetime | None
    created_at: datetime
    updated_at: datetime
    last_error: str | None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_REBALANCE_STATUSES


@dataclass(frozen=True, slots=True)
class SlippageEntry:
    """Intended vs filled price of one order (positive ``slippage_bps`` = cost)."""

    client_order_id: str
    strategy: str
    rebalance_date: date
    symbol: str
    side: OrderSide
    intended_qty: Decimal | None
    intended_notional: Decimal | None
    reference_price: float
    reference_source: str
    reference_as_of: datetime
    filled_qty: Decimal
    fill_price: float
    slippage_bps: float
    final_status: str
    filled_at: datetime
    est_sec_fee: float
    est_taf_fee: float
    est_cat_fee: float
    fee_schedule: str


# ------------------------------------------------------------------ encoding helpers


def _decimal_text(value: object, field: str, *, positive: bool) -> str:
    if type(value) is not Decimal or not value.is_finite() or value < 0:
        raise StateStoreError(f"{field} must be a finite Decimal >= 0")
    if positive and value == 0:
        raise StateStoreError(f"{field} must be > 0")
    return format(value, "f")


def _opt_decimal_text(value: object, field: str) -> str | None:
    return None if value is None else _decimal_text(value, field, positive=True)


def _parse_decimal(value: object, field: str) -> Decimal:
    if type(value) is not str or _DECIMAL_TEXT.fullmatch(value) is None:
        raise StateStoreError(f"stored {field} is not a decimal string")
    return Decimal(value)


def _parse_opt_decimal(value: object, field: str) -> Decimal | None:
    return None if value is None else _parse_decimal(value, field)


def _positive_float(value: object, field: str) -> float:
    if type(value) is not float or not math.isfinite(value) or value <= 0:
        raise StateStoreError(f"{field} must be a positive finite float")
    return value


def _non_negative_float(value: object, field: str) -> float:
    if type(value) is not float or not math.isfinite(value) or value < 0:
        raise StateStoreError(f"{field} must be a finite float >= 0")
    return value


def _matching(value: object, pattern: re.Pattern[str], field: str) -> str:
    if type(value) is not str or pattern.fullmatch(value) is None:
        raise StateStoreError(f"invalid {field} {value!r}")
    return value


def _short_text(value: object, field: str) -> str:
    if type(value) is not str or not value:
        raise StateStoreError(f"{field} must be a non-empty string")
    return value[:_MAX_TEXT]


def _side(value: object) -> OrderSide:
    if type(value) is not OrderSide:
        raise StateStoreError("side must be an OrderSide")
    return value


_ORDER_COLUMNS: Final = (
    "client_order_id, strategy, rebalance_date, symbol, side, qty, notional, fractional, "
    "reference_price, reference_source, reference_as_of, position_qty_before, status, "
    "broker_order_id, filled_qty, filled_avg_price, broker_updated_at, created_at, updated_at, "
    "last_error"
)
_SLIPPAGE_COLUMNS: Final = (
    "client_order_id, strategy, rebalance_date, symbol, side, intended_qty, intended_notional, "
    "reference_price, reference_source, reference_as_of, filled_qty, fill_price, slippage_bps, "
    "final_status, filled_at, est_sec_fee, est_taf_fee, est_cat_fee, fee_schedule"
)


def _stored_positive(value: object, field: str) -> float:
    number = _float(value, field)
    if number <= 0:
        raise StateStoreError(f"stored {field} is not positive")
    return number


def _stored_non_negative(value: object, field: str) -> float:
    number = _float(value, field)
    if number < 0:
        raise StateStoreError(f"stored {field} is negative")
    return number


def _stored_sizes(qty: object, notional: object) -> tuple[Decimal | None, Decimal | None]:
    sizes = _parse_opt_decimal(qty, "qty"), _parse_opt_decimal(notional, "notional")
    if (sizes[0] is None) == (sizes[1] is None):
        raise StateStoreError("stored order has not exactly one of qty or notional")
    return sizes


def _decode_order(row: tuple[object, ...]) -> RebalanceOrderRecord:
    """Strict decode (F-1257): a value the ledger cannot have written raises StateStoreError."""
    if len(row) != 20:
        raise StateStoreError("stored rebalance order has the wrong column count")
    (cid, strategy, day, symbol, side, qty, notional, fractional, ref_price, ref_source) = row[:10]
    (ref_as_of, before, status, broker_id, filled, avg, broker_ts, created, updated) = row[10:19]
    error = row[19]
    if fractional not in (0, 1) or type(fractional) is not int:
        raise StateStoreError("stored fractional flag is not 0 or 1")
    size_qty, size_notional = _stored_sizes(qty, notional)
    return RebalanceOrderRecord(
        client_order_id=_matching(cid, _CLIENT_ID, "stored client_order_id"),
        strategy=_matching(strategy, _STRATEGY, "stored strategy"),
        rebalance_date=_parse_date(day, "rebalance_date"),
        symbol=_matching(symbol, _SYMBOL, "stored symbol"),
        side=OrderSide(_choice(side, ("buy", "sell"), "side")),
        qty=size_qty,
        notional=size_notional,
        fractional=fractional == 1,
        reference_price=_stored_positive(ref_price, "reference_price"),
        reference_source=_choice(ref_source, _REFERENCE_SOURCES, "reference_source"),
        reference_as_of=_parse_ts(ref_as_of, "reference_as_of"),
        position_qty_before=_parse_decimal(before, "position_qty_before"),
        status=cast(RebalanceOrderStatus, _choice(status, REBALANCE_STATUSES, "status")),
        broker_order_id=_opt_str(broker_id, "broker_order_id"),
        filled_qty=_parse_decimal(filled, "filled_qty"),
        filled_avg_price=None if avg is None else _stored_positive(avg, "filled_avg_price"),
        broker_updated_at=_parse_opt_ts(broker_ts, "broker_updated_at"),
        created_at=_parse_ts(created, "created_at"),
        updated_at=_parse_ts(updated, "updated_at"),
        last_error=_opt_str(error, "last_error"),
    )


def _decode_slippage(row: tuple[object, ...]) -> SlippageEntry:
    """Strict decode (F-1257): types, finiteness and enums are checked, never cast."""
    if len(row) != 19:
        raise StateStoreError("stored slippage row has the wrong column count")
    intended_qty = _parse_opt_decimal(row[5], "intended_qty")
    intended_notional = _parse_opt_decimal(row[6], "intended_notional")
    if (intended_qty is None) == (intended_notional is None):
        raise StateStoreError("stored slippage row has not exactly one intended size")
    return SlippageEntry(
        client_order_id=_matching(row[0], _CLIENT_ID, "stored client_order_id"),
        strategy=_matching(row[1], _STRATEGY, "stored strategy"),
        rebalance_date=_parse_date(row[2], "rebalance_date"),
        symbol=_matching(row[3], _SYMBOL, "stored symbol"),
        side=OrderSide(_choice(row[4], ("buy", "sell"), "side")),
        intended_qty=intended_qty,
        intended_notional=intended_notional,
        reference_price=_stored_positive(row[7], "reference_price"),
        reference_source=_choice(row[8], _REFERENCE_SOURCES, "reference_source"),
        reference_as_of=_parse_ts(row[9], "reference_as_of"),
        filled_qty=_parse_decimal(row[10], "filled_qty"),
        fill_price=_stored_positive(row[11], "fill_price"),
        slippage_bps=_float(row[12], "slippage_bps"),
        final_status=_choice(row[13], _SLIPPAGE_FINAL, "final_status"),
        filled_at=_parse_ts(row[14], "filled_at"),
        est_sec_fee=_stored_non_negative(row[15], "est_sec_fee"),
        est_taf_fee=_stored_non_negative(row[16], "est_taf_fee"),
        est_cat_fee=_stored_non_negative(row[17], "est_cat_fee"),
        fee_schedule=_matching(row[18], re.compile(r".{1,500}", re.DOTALL), "stored fee_schedule"),
    )


# ------------------------------------------------------------------ the ledger


class RebalanceLedger:
    """The single writer of the rebalance ledger file."""

    def __init__(self, path: Path, *, now: datetime) -> None:
        if not isinstance(path, Path):
            raise StateStoreError("path must be a pathlib.Path")
        stamp = ts_text(now, "now")  # validate before touching the filesystem
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock: WriterLock | None = WriterLock(path.parent / LEDGER_LOCK_FILE_NAME)
        try:
            conn = sqlite3.connect(path, isolation_level=None)
        except sqlite3.Error as exc:
            self._release_lock()
            raise StateStoreError(f"cannot open rebalance ledger: {exc}") from None
        try:
            _configure(conn)
            self._store_id = _migrate(conn, stamp)
        except BaseException:
            conn.close()
            self._release_lock()
            raise
        self._conn: sqlite3.Connection | None = conn
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    @property
    def store_id(self) -> str:
        return self._store_id

    def close(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            conn.close()
        self._release_lock()

    def __enter__(self) -> RebalanceLedger:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _release_lock(self) -> None:
        lock, self._lock = getattr(self, "_lock", None), None
        if lock is not None:
            lock.release()

    def _connection(self) -> sqlite3.Connection:
        if self._conn is None:
            raise StateStoreError("rebalance ledger is closed")
        return self._conn

    @contextmanager
    def _txn(self) -> Iterator[sqlite3.Connection]:
        conn = self._connection()
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise StateStoreError(f"cannot begin a write transaction: {exc}") from exc
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if isinstance(exc, sqlite3.Error):
                raise StateStoreError(f"rebalance ledger error: {exc}") from exc
            raise

    # ------------------------------------------------------------ reads

    def order(self, client_order_id: str) -> RebalanceOrderRecord | None:
        row = (
            self._connection()
            .execute(
                f"SELECT {_ORDER_COLUMNS} FROM rebalance_orders WHERE client_order_id = ?",  # noqa: S608 # nosec B608 - constant columns, bound params
                (client_order_id,),
            )
            .fetchone()
        )
        return None if row is None else _decode_order(row)

    def orders_for(self, strategy: str, rebalance_date: date) -> tuple[RebalanceOrderRecord, ...]:
        """Every order of one rebalance, in creation order."""
        _matching(strategy, _STRATEGY, "strategy")
        day = date_text(rebalance_date, "rebalance_date")
        rows = (
            self._connection()
            .execute(
                f"SELECT {_ORDER_COLUMNS} FROM rebalance_orders "  # noqa: S608 # nosec B608 - constant columns, bound params
                "WHERE strategy = ? AND rebalance_date = ? ORDER BY created_at, client_order_id",
                (strategy, day),
            )
            .fetchall()
        )
        return tuple(_decode_order(row) for row in rows)

    def events(self, client_order_id: str) -> tuple[tuple[str, str | None, str], ...]:
        """``(event, from_status, to_status)`` of one order, oldest first (audit/tests)."""
        rows = (
            self._connection()
            .execute(
                "SELECT event, from_status, to_status FROM rebalance_order_events "
                "WHERE client_order_id = ? ORDER BY id",
                (client_order_id,),
            )
            .fetchall()
        )
        return tuple((r[0], r[1], r[2]) for r in rows)

    def slippage_log(self) -> tuple[SlippageEntry, ...]:
        rows = (
            self._connection()
            .execute(
                f"SELECT {_SLIPPAGE_COLUMNS} FROM slippage_log ORDER BY id"  # noqa: S608 # nosec B608 - constant columns, bound params
            )
            .fetchall()
        )
        return tuple(_decode_slippage(row) for row in rows)

    # ------------------------------------------------------------ writes

    def begin_submit(self, order: NewRebalanceOrder, *, now: datetime) -> RebalanceOrderRecord:
        """Insert ``order`` as ``submitting`` and commit, before the broker call is made.

        A second order for the same ``(strategy, rebalance_date, symbol)`` or the same client id
        is refused, so no rerun can ever create a second order for one rebalance.
        """
        if not isinstance(order, NewRebalanceOrder):
            raise StateStoreError("order must be a NewRebalanceOrder")
        stamp = ts_text(now, "now")
        cid = _matching(order.client_order_id, _CLIENT_ID, "client_order_id")
        side = _side(order.side)
        if (order.qty is None) == (order.notional is None):
            raise StateStoreError("exactly one of qty or notional must be set")
        if order.notional is not None and side is not OrderSide.BUY:
            raise StateStoreError("notional orders are BUY only")
        if type(order.fractional) is not bool:
            raise StateStoreError("fractional must be a bool")
        if order.reference_source not in _REFERENCE_SOURCES:
            raise StateStoreError("reference_source must be mid, last, open or close")
        values = (
            cid,
            _matching(order.strategy, _STRATEGY, "strategy"),
            date_text(order.rebalance_date, "rebalance_date"),
            _matching(order.symbol, _SYMBOL, "symbol"),
            side.value,
            _opt_decimal_text(order.qty, "qty"),
            _opt_decimal_text(order.notional, "notional"),
            int(order.fractional),
            _positive_float(order.reference_price, "reference_price"),
            order.reference_source,
            ts_text(order.reference_as_of, "reference_as_of"),
            _decimal_text(order.position_qty_before, "position_qty_before", positive=False),
            stamp,
        )
        with self._txn() as conn:
            clash = conn.execute(
                "SELECT client_order_id FROM rebalance_orders WHERE client_order_id = ? "
                "OR (strategy = ? AND rebalance_date = ? AND symbol = ?)",
                (cid, values[1], values[2], values[3]),
            ).fetchone()
            if clash is not None:
                raise StateStoreError(
                    f"already_recorded: an order for {values[3]} on {values[2]} exists ({clash[0]})"
                )
            conn.execute(
                "INSERT INTO rebalance_orders (client_order_id, strategy, rebalance_date, symbol, "
                "side, qty, notional, fractional, order_type, time_in_force, reference_price, "
                "reference_source, reference_as_of, position_qty_before, status, filled_qty, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'market', 'day', ?, ?, ?, "
                "?, 'submitting', '0', ?, ?)",
                (*values, stamp),
            )
            _event(conn, cid, stamp, event="begin_submit", from_status=None, to_status="submitting")
        record = self.order(cid)
        if record is None:  # pragma: no cover - just inserted in a committed transaction
            raise StateStoreError("inserted order vanished")
        return record

    def record_broker_state(
        self,
        client_order_id: str,
        *,
        status: RebalanceOrderStatus,
        broker_order_id: str,
        broker_status: str,
        filled_qty: Decimal,
        filled_avg_price: float | None,
        broker_updated_at: datetime,
        now: datetime,
    ) -> RebalanceOrderRecord:
        """Apply a broker observation: forward-only status, monotonic fills, stable broker id."""
        stamp = ts_text(now, "now")
        if status not in _BROKER_STATES:
            raise StateStoreError(f"{status!r} is not a broker-reported status")
        if type(broker_order_id) is not str or not broker_order_id:
            raise StateStoreError("broker_order_id must be a non-empty string")
        filled_text = _decimal_text(filled_qty, "filled_qty", positive=False)
        broker_ts = ts_text(broker_updated_at, "broker_updated_at")
        if filled_avg_price is not None:
            _positive_float(filled_avg_price, "filled_avg_price")
        if filled_qty > 0 and filled_avg_price is None:
            raise StateStoreError("a filled quantity needs a filled_avg_price")
        with self._txn() as conn:
            current = self._locked_order(conn, client_order_id)
            if current.broker_order_id not in (None, broker_order_id):
                raise StateStoreError("broker_order_id changed for a recorded order")
            if filled_qty < current.filled_qty:
                raise StateStoreError("filled_qty decreased (fills never go backwards)")
            if current.qty is not None and filled_qty > current.qty:
                raise StateStoreError("filled_qty exceeds the ordered qty")
            unchanged = (
                status == current.status
                and broker_order_id == current.broker_order_id
                and filled_qty == current.filled_qty
                and filled_avg_price == current.filled_avg_price
            )
            if current.is_terminal:
                if unchanged:
                    return current  # an identical re-observation of a final state
                raise StateStoreError(
                    f"order {client_order_id} is {current.status}; it cannot change"
                )
            if status not in _ALLOWED[current.status]:
                raise StateStoreError(f"illegal transition {current.status} -> {status}")
            if unchanged:
                return current
            conn.execute(
                "UPDATE rebalance_orders SET status = ?, broker_order_id = ?, filled_qty = ?, "
                "filled_avg_price = ?, broker_updated_at = ?, updated_at = ? WHERE client_order_id = ?",
                (
                    status,
                    broker_order_id,
                    filled_text,
                    filled_avg_price,
                    broker_ts,
                    stamp,
                    client_order_id,
                ),
            )
            _event(
                conn,
                client_order_id,
                stamp,
                event="broker_state",
                from_status=current.status,
                to_status=status,
                broker_status=_short_text(broker_status, "broker_status"),
                filled_qty=filled_text,
                price=filled_avg_price,
            )
        return self._existing(client_order_id)

    def mark_unknown(self, client_order_id: str, *, error: str, now: datetime) -> None:
        """``submitting -> unknown`` (outcome unknown); on ``unknown`` it only logs the event."""
        self._mark(client_order_id, "unknown", error, now, from_allowed=("submitting", "unknown"))

    def mark_rejected(self, client_order_id: str, *, error: str, now: datetime) -> None:
        """``submitting -> rejected`` (an explicit, non-duplicate broker rejection)."""
        self._mark(client_order_id, "rejected", error, now, from_allowed=("submitting",))

    def _mark(
        self,
        client_order_id: str,
        status: RebalanceOrderStatus,
        error: str,
        now: datetime,
        *,
        from_allowed: tuple[str, ...],
    ) -> None:
        stamp = ts_text(now, "now")
        text = _short_text(error, "error")
        with self._txn() as conn:
            current = self._locked_order(conn, client_order_id)
            if current.status not in from_allowed:
                raise StateStoreError(f"illegal transition {current.status} -> {status}")
            conn.execute(
                "UPDATE rebalance_orders SET status = ?, last_error = ?, updated_at = ? "
                "WHERE client_order_id = ?",
                (status, text, stamp, client_order_id),
            )
            _event(
                conn,
                client_order_id,
                stamp,
                event=f"mark_{status}",
                from_status=current.status,
                to_status=status,
                detail=text,
            )

    def record_slippage(self, entry: SlippageEntry, *, now: datetime) -> bool:
        """Append the slippage row of one order; ``False`` if an identical row already exists.

        A different row for the same order is refused (append-only, fail closed).
        """
        if not isinstance(entry, SlippageEntry):
            raise StateStoreError("entry must be a SlippageEntry")
        stamp = ts_text(now, "now")
        if entry.final_status not in _SLIPPAGE_FINAL:
            raise StateStoreError("final_status must be filled, canceled or expired")
        if (entry.intended_qty is None) == (entry.intended_notional is None):
            raise StateStoreError("exactly one of intended_qty or intended_notional")
        if type(entry.slippage_bps) is not float or not math.isfinite(entry.slippage_bps):
            raise StateStoreError("slippage_bps must be a finite float")
        values = (
            _matching(entry.client_order_id, _CLIENT_ID, "client_order_id"),
            _matching(entry.strategy, _STRATEGY, "strategy"),
            date_text(entry.rebalance_date, "rebalance_date"),
            _matching(entry.symbol, _SYMBOL, "symbol"),
            _side(entry.side).value,
            _opt_decimal_text(entry.intended_qty, "intended_qty"),
            _opt_decimal_text(entry.intended_notional, "intended_notional"),
            _positive_float(entry.reference_price, "reference_price"),
            _short_text(entry.reference_source, "reference_source"),
            ts_text(entry.reference_as_of, "reference_as_of"),
            _decimal_text(entry.filled_qty, "filled_qty", positive=True),
            _positive_float(entry.fill_price, "fill_price"),
            entry.slippage_bps,
            entry.final_status,
            ts_text(entry.filled_at, "filled_at"),
            _non_negative_float(entry.est_sec_fee, "est_sec_fee"),
            _non_negative_float(entry.est_taf_fee, "est_taf_fee"),
            _non_negative_float(entry.est_cat_fee, "est_cat_fee"),
            _short_text(entry.fee_schedule, "fee_schedule"),
        )
        with self._txn() as conn:
            existing = conn.execute(
                f"SELECT {_SLIPPAGE_COLUMNS} FROM slippage_log WHERE client_order_id = ?",  # noqa: S608 # nosec B608 - constant columns, bound params
                (values[0],),
            ).fetchone()
            if existing is not None:
                if tuple(existing) == values:
                    return False
                raise StateStoreError(
                    f"slippage for {values[0]} is already recorded with different values"
                )
            self._locked_order(conn, values[0])  # the order must exist (FK, explicit error)
            conn.execute(
                f"INSERT INTO slippage_log ({_SLIPPAGE_COLUMNS}, recorded_at) "  # noqa: S608 # nosec B608 - constant columns, bound params
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (*values, stamp),
            )
        return True

    def _locked_order(self, conn: sqlite3.Connection, client_order_id: str) -> RebalanceOrderRecord:
        row = conn.execute(
            f"SELECT {_ORDER_COLUMNS} FROM rebalance_orders WHERE client_order_id = ?",  # noqa: S608 # nosec B608 - constant columns, bound params
            (client_order_id,),
        ).fetchone()
        if row is None:
            raise StateStoreError(f"unknown rebalance order {client_order_id!r}")
        return _decode_order(row)

    def _existing(self, client_order_id: str) -> RebalanceOrderRecord:
        record = self.order(client_order_id)
        if record is None:  # pragma: no cover - rows are never deleted (trigger)
            raise StateStoreError(f"unknown rebalance order {client_order_id!r}")
        return record


def _event(
    conn: sqlite3.Connection,
    client_order_id: str,
    ts: str,
    *,
    event: str,
    from_status: str | None,
    to_status: str,
    detail: str | None = None,
    broker_status: str | None = None,
    filled_qty: str | None = None,
    price: float | None = None,
) -> None:
    conn.execute(
        "INSERT INTO rebalance_order_events (client_order_id, ts, event, from_status, to_status, "
        "broker_status, filled_qty, price, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            client_order_id,
            ts,
            event,
            from_status,
            to_status,
            broker_status,
            filled_qty,
            price,
            detail,
        ),
    )


def _configure(conn: sqlite3.Connection) -> None:
    mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()
    if mode is None or str(mode[0]).lower() != "wal":
        raise StateStoreError("rebalance ledger must use journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    if conn.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
        raise StateStoreError("SQLite foreign key enforcement is unavailable")


_REQUIRED_TABLES: Final = frozenset(
    {"meta", "schema_version", "rebalance_orders", "rebalance_order_events", "slippage_log"}
)
_REQUIRED_TRIGGERS: Final = frozenset(
    {
        "rebalance_orders_no_delete",
        "rebalance_order_events_no_update",
        "rebalance_order_events_no_delete",
        "slippage_log_no_update",
        "slippage_log_no_delete",
    }
)


def _check_schema_objects(conn: sqlite3.Connection, tables: set[str]) -> None:
    """Refuse a ledger whose tables or append-only triggers were removed or added."""
    if tables != _REQUIRED_TABLES:
        raise StateStoreError(
            f"rebalance ledger tables {sorted(tables)} != expected {sorted(_REQUIRED_TABLES)}"
        )
    triggers = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    }
    if triggers != _REQUIRED_TRIGGERS:
        raise StateStoreError("rebalance ledger append-only triggers are missing or altered")


def _migrate(conn: sqlite3.Connection, stamp: str) -> str:
    """Create the schema in one transaction, or verify an existing ledger; return store_id."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if not tables:
            store_id = uuid.uuid4().hex
            for statement in split_statements(LEDGER_SCHEMA):
                conn.execute(statement)
            conn.executemany(
                "INSERT INTO meta (key, value) VALUES (?, ?)",
                (("kind", LEDGER_KIND), ("store_id", store_id), ("created_at", stamp)),
            )
            conn.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (LEDGER_SCHEMA_VERSION, stamp),
            )
        else:
            if "meta" not in tables or "schema_version" not in tables:
                raise StateStoreError("existing file is not a SEMI-EDGE rebalance ledger")
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            if meta.get("kind") != LEDGER_KIND:
                raise StateStoreError("existing file is not a SEMI-EDGE rebalance ledger")
            _check_schema_objects(conn, tables)  # F-1257: every table and append-only trigger
            versions = [row[0] for row in conn.execute("SELECT version FROM schema_version")]
            if versions != [LEDGER_SCHEMA_VERSION]:
                raise StateStoreError(f"unsupported rebalance ledger schema versions {versions}")
            store_id = meta.get("store_id", "")
            if type(store_id) is not str or re.fullmatch(r"[0-9a-f]{32}", store_id) is None:
                raise StateStoreError("rebalance ledger store_id is missing or malformed")
        conn.execute("COMMIT")
    except BaseException as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        if isinstance(exc, sqlite3.Error):
            raise StateStoreError(f"cannot initialise rebalance ledger: {exc}") from None
        raise
    return store_id
