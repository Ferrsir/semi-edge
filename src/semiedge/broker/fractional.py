"""Fractional / notional order contract for the periodic paper rebalancer (#287).

The whole-share :class:`semiedge.broker.gateway.OrderRequest` (``qty: int``, ``opg`` entries) and
the ``SimGateway`` / ``RiskManager`` integer invariants are deliberately left unchanged. A
quarterly ETF rebalance needs fractional quantities and dollar notionals, which Alpaca accepts
only as regular-session ``time_in_force="day"`` orders (never ``opg``/``cls``/``gtc``/``ioc``/
``fok``), so this module defines a separate, narrower contract:

* :class:`FractionalOrderRequest` is always a simple ``market`` ``day`` order with
  ``extended_hours=False``. It carries ``qty`` (at most 9 decimals) **or** ``notional`` (BUY only,
  at least ``$1.00``, at most 2 decimals), never both.
* :class:`FractionalBrokerOrder` is the normalised broker view of such an order.
* :class:`AssetInfo` holds the runtime ``tradable`` / ``fractionable`` flags, read before every
  rebalance and never hard-coded.
* :class:`FractionalGateway` is the protocol the rebalancer talks to.

No module here builds a client or makes a network call. The concrete Alpaca PAPER implementation
is a follow-up: by spec ``phase2-4-interfaces.md`` §0.5 only ``src/semiedge/broker/gateway.py`` may
ever reference SDK order methods (T9/#21 adds that single-file allowlist). It must build its
client only through :func:`semiedge.safety.broker.create_paper_trading_client`, check it with
:func:`semiedge.safety.broker.assert_paper_client`, call
:func:`semiedge.safety.modes.assert_order_submission_allowed` before every write, always send
``extended_hours=False``, and map HTTP 429 to :class:`BrokerRateLimited`, timeouts / connection
resets / 5xx after sending to :class:`~semiedge.broker.gateway.SubmitOutcomeUnknown`, and other
4xx to :class:`~semiedge.broker.gateway.OrderRejected`. Method names deliberately equal no SDK
``TradingClient`` method name (§0.5 scan (c)).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_FLOOR, Decimal, InvalidOperation
from typing import Final, Literal, Protocol

from semiedge.broker.account import AccountSnapshot, BrokerDataError, BrokerError
from semiedge.broker.gateway import BrokerOrderStatus, UnmappableBrokerStatus
from semiedge.risk.types import OrderSide
from semiedge.state.rebalance_ledger import RebalanceOrderStatus

__all__ = [
    "MAX_CLIENT_ORDER_ID_LENGTH",
    "MIN_NOTIONAL",
    "NOTIONAL_DECIMALS",
    "QTY_DECIMALS",
    "AssetInfo",
    "BrokerRateLimited",
    "FractionalBrokerOrder",
    "FractionalGateway",
    "FractionalOrderRequest",
    "fractional_local_status",
    "quantize_down",
]

QTY_DECIMALS: Final = 9  # Alpaca accepts at most 9 decimal places for fractional qty
NOTIONAL_DECIMALS: Final = 2  # and at most 2 for a dollar notional
MIN_NOTIONAL: Final = Decimal("1.00")  # Alpaca's minimum notional order
MAX_CLIENT_ORDER_ID_LENGTH: Final = 48  # SEMI-EDGE limit (Alpaca allows 128), §6.2
_SYMBOL: Final = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
_ASSET_STATUSES: Final = frozenset({"active", "inactive"})


class BrokerRateLimited(BrokerError):  # noqa: N818 - mirrors SubmitOutcomeUnknown's naming
    """HTTP 429: the broker refused the call before processing it; retry later, bounded."""


def quantize_down(value: Decimal, places: int) -> Decimal:
    """``value`` rounded toward negative infinity to ``places`` decimals (exact, no float)."""
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_FLOOR)


def _decimal(value: object, label: str, places: int) -> Decimal:
    if type(value) is not Decimal or not value.is_finite() or value <= 0:
        raise ValueError(f"{label} must be a positive finite Decimal")
    try:
        exact = quantize_down(value, places) == value
    except InvalidOperation:
        exact = False
    if not exact:
        raise ValueError(f"{label} allows at most {places} decimal places")
    return value


def _utc(value: object, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise BrokerDataError(f"{label} must be a timezone-aware datetime")
    return value


@dataclass(frozen=True, slots=True)
class AssetInfo:
    """The runtime eligibility flags of one asset (Alpaca ``GET /v2/assets/{symbol}``)."""

    symbol: str
    asset_class: str
    status: str
    tradable: bool
    fractionable: bool

    def __post_init__(self) -> None:
        if type(self.symbol) is not str or _SYMBOL.fullmatch(self.symbol) is None:
            raise BrokerDataError("asset: symbol must be an upper-case ticker symbol")
        if type(self.asset_class) is not str or not self.asset_class:
            raise BrokerDataError(f"asset {self.symbol}: asset_class must be a non-empty string")
        if self.status not in _ASSET_STATUSES:
            raise BrokerDataError(f"asset {self.symbol}: status must be 'active' or 'inactive'")
        for name in ("tradable", "fractionable"):
            if type(getattr(self, name)) is not bool:  # never coerce a malformed flag (F-009)
                raise BrokerDataError(f"asset {self.symbol}: {name} must be a boolean")

    @property
    def can_trade(self) -> bool:
        """Active, tradable US equity (ETFs are ``us_equity`` at Alpaca); never options/crypto."""
        return self.status == "active" and self.tradable and self.asset_class == "us_equity"


@dataclass(frozen=True, slots=True)
class FractionalOrderRequest:
    """A simple market ``day`` order sized by ``qty`` xor ``notional``; never ``opg``."""

    client_order_id: str
    symbol: str
    side: OrderSide
    qty: Decimal | None
    notional: Decimal | None
    order_type: Literal["market"] = "market"
    time_in_force: Literal["day"] = "day"
    extended_hours: Literal[False] = False

    def __post_init__(self) -> None:
        cid = self.client_order_id
        if type(cid) is not str or not cid or len(cid) > MAX_CLIENT_ORDER_ID_LENGTH:
            raise ValueError(
                f"client_order_id must be a non-empty string of at most "
                f"{MAX_CLIENT_ORDER_ID_LENGTH} characters"
            )
        if type(self.symbol) is not str or _SYMBOL.fullmatch(self.symbol) is None:
            raise ValueError("symbol does not match the universe pattern")
        if f"-{self.symbol}-" not in cid:
            raise ValueError("client_order_id symbol differs from the request symbol")
        if type(self.side) is not OrderSide:  # F-248: "buy" == BUY but is not BUY
            raise ValueError("side must be an OrderSide (BUY or SELL)")
        if (self.qty is None) == (self.notional is None):
            raise ValueError("exactly one of qty or notional must be set")
        if self.qty is not None:
            _decimal(self.qty, "qty", QTY_DECIMALS)
        if self.notional is not None:
            _decimal(self.notional, "notional", NOTIONAL_DECIMALS)
            if self.notional < MIN_NOTIONAL:
                raise ValueError(f"notional must be at least {MIN_NOTIONAL}")
            if self.side is not OrderSide.BUY:
                raise ValueError("notional is only used for BUY orders; sells use exact qty")
        if self.order_type != "market":
            raise ValueError("fractional rebalance orders are market orders")
        if self.time_in_force != "day":
            # Alpaca rejects fractional/notional orders with opg, cls, gtc, ioc or fok.
            raise ValueError("fractional/notional orders must use time_in_force='day', never opg")
        if self.extended_hours is not False:
            raise ValueError("extended-hours orders are not allowed")


@dataclass(frozen=True, slots=True)
class FractionalBrokerOrder:
    """The broker's view of one :class:`FractionalOrderRequest`."""

    broker_order_id: str
    client_order_id: str
    symbol: str
    side: OrderSide
    qty: Decimal | None
    notional: Decimal | None
    filled_qty: Decimal
    filled_avg_price: float | None
    status: BrokerOrderStatus
    submitted_at: datetime | None
    updated_at: datetime

    def __post_init__(self) -> None:
        for name in ("broker_order_id", "client_order_id"):
            if type(getattr(self, name)) is not str or not getattr(self, name):
                raise BrokerDataError(f"order: {name} must be a non-empty string")
        if type(self.symbol) is not str or _SYMBOL.fullmatch(self.symbol) is None:
            raise BrokerDataError("order: symbol must be an upper-case ticker symbol")
        if type(self.side) is not OrderSide:
            raise BrokerDataError("order: side must be an OrderSide")
        if type(self.status) is not BrokerOrderStatus:
            raise BrokerDataError("order: status must be a BrokerOrderStatus")
        self._check_size()
        self._check_fill()
        if self.submitted_at is not None:
            _utc(self.submitted_at, "order: submitted_at")
        _utc(self.updated_at, "order: updated_at")

    def _check_size(self) -> None:
        if (self.qty is None) == (self.notional is None):
            raise BrokerDataError("order: exactly one of qty or notional must be set")
        for name in ("qty", "notional"):
            value = getattr(self, name)
            if value is not None and (
                type(value) is not Decimal or not value.is_finite() or value <= 0
            ):
                raise BrokerDataError(f"order: {name} must be a positive finite Decimal")

    def _check_fill(self) -> None:
        filled = self.filled_qty
        if type(filled) is not Decimal or not filled.is_finite() or filled < 0:
            raise BrokerDataError("order: filled_qty must be a finite Decimal >= 0")
        if self.qty is not None and filled > self.qty:
            raise BrokerDataError("order: filled_qty exceeds the ordered qty")
        price = self.filled_avg_price
        if price is not None and (
            type(price) is not float or not math.isfinite(price) or price <= 0
        ):
            raise BrokerDataError("order: filled_avg_price must be a positive finite float")
        if filled > 0 and price is None:
            raise BrokerDataError("order: a filled quantity needs a filled_avg_price")
        if self.status is BrokerOrderStatus.FILLED and filled == 0:
            raise BrokerDataError("order: status filled with zero filled_qty")


class FractionalGateway(Protocol):
    """What the rebalancer may ask of a broker. See the module docstring for the contract."""

    def read_asset(self, symbol: str) -> AssetInfo: ...
    def send_fractional_order(self, order_request: FractionalOrderRequest) -> FractionalBrokerOrder:
        """Submit once. Duplicate client ids raise ``OrderRejected(duplicate_client_order_id)``."""
        ...

    def lookup_fractional_order(self, client_order_id: str) -> FractionalBrokerOrder | None:
        """The order with this client id, or ``None`` only on a confirmed HTTP 404."""
        ...

    def get_account_snapshot(self) -> AccountSnapshot: ...


_ACCEPTED: Final = frozenset(
    {
        BrokerOrderStatus.NEW,
        BrokerOrderStatus.PENDING_NEW,
        BrokerOrderStatus.ACCEPTED,
        BrokerOrderStatus.HELD,
    }
)
_DIRECT: Final[dict[BrokerOrderStatus, RebalanceOrderStatus]] = {
    BrokerOrderStatus.PARTIALLY_FILLED: "partially_filled",
    BrokerOrderStatus.FILLED: "filled",
    BrokerOrderStatus.CANCELED: "canceled",
    BrokerOrderStatus.EXPIRED: "expired",
    BrokerOrderStatus.REJECTED: "rejected",
    BrokerOrderStatus.PENDING_CANCEL: "cancel_pending",
}


def fractional_local_status(order: FractionalBrokerOrder) -> RebalanceOrderStatus:
    """The §6.4 broker-to-local mapping for rebalance orders.

    ``replaced`` and ``other`` (and ``done_for_day`` with open quantity) raise
    :class:`UnmappableBrokerStatus`: the rebalancer never replaces orders, so these block it.
    """
    status = order.status
    if status in _ACCEPTED:
        return "accepted"
    if status in _DIRECT:
        return _DIRECT[status]
    if status is BrokerOrderStatus.DONE_FOR_DAY:
        if order.qty is not None and order.filled_qty < order.qty:
            raise UnmappableBrokerStatus("done_for_day with open quantity")
        if order.qty is None:
            raise UnmappableBrokerStatus("done_for_day on a notional order")
        return "expired"
    raise UnmappableBrokerStatus(f"broker status {status.value!r} is never expected")
