"""Offline fakes for the periodic paper rebalancer tests (#287). No network, no credentials.

``FakeGateway`` implements :class:`semiedge.broker.fractional.FractionalGateway` in memory and
emulates the broker behaviour the executor relies on: duplicate client ids are rejected, orders
start ``accepted`` and fill only when a test says so, HTTP 429 / unknown outcomes can be injected.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml

from semiedge.broker.account import AccountSnapshot, BrokerError, PositionSnapshot
from semiedge.broker.fractional import (
    AssetInfo,
    BrokerRateLimited,
    FractionalBrokerOrder,
    FractionalOrderRequest,
    quantize_down,
)
from semiedge.broker.gateway import BrokerOrderStatus, OrderRejected, SubmitOutcomeUnknown
from semiedge.execution.rebalancer import (
    PriceQuote,
    RebalanceConstraints,
    RebalanceJob,
    RegulatoryFeeSchedule,
)
from semiedge.risk.types import OrderSide
from semiedge.safety.modes import TradingMode

# factor_etf_v1 decides at the last XNYS close of the quarter and trades after the next open.
DECISION = date(2026, 12, 31)
NOW = datetime(2027, 1, 4, 14, 35, tzinfo=UTC)  # 09:35 New York, regular session
STRATEGY = "factor_etf_v1"
UNIVERSE = ("MTUM", "QUAL", "SHY", "VLUE")
PRICES = {"QUAL": 180.0, "VLUE": 110.0, "MTUM": 200.0, "SHY": 82.0}
# Within today's src/semiedge/safety/limits.py ceilings (25 % per position, 75 % gross).
CEILING_SAFE_TARGETS = {"QUAL": 0.25, "VLUE": 0.25, "MTUM": 0.25, "SHY": 0.0}
# The factor_etf_v1 static_ew weights (PR #292 target_weights): above today's ceilings.
STATIC_EW_TARGETS = {"QUAL": 1 / 3, "VLUE": 1 / 3, "MTUM": 1 / 3, "SHY": 0.0}
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "rebalance"

# Illustrative 2026 live-fee rates from docs/research/alpaca_paper_execution_2026.md (PR #288).
FEES = RegulatoryFeeSchedule(
    label="test-2026",
    sec_fee_per_dollar_sold=20.60 / 1_000_000,
    taf_per_share_sold=0.000195,
    taf_max_per_trade=9.79,
    cat_per_share=0.000003,
)


def constraints(**overrides: object) -> RebalanceConstraints:
    fields: dict[str, object] = {
        "max_positions": 4,
        "max_position_pct": 0.25,
        "max_gross_exposure_pct": 0.75,
        "drift_threshold_pct": 0.01,
        "min_trade_notional": 5.0,
        "cash_buffer_pct": 0.005,
        "max_quote_age": timedelta(minutes=15),
        "allow_fractional": True,
    }
    fields.update(overrides)
    return RebalanceConstraints(**fields)  # type: ignore[arg-type]


def fixture_constraints() -> RebalanceConstraints:
    """The #286 values from the test fixture (NOT an approved profile; see the file header)."""
    raw = yaml.safe_load((FIXTURE_DIR / "risk_factor.fixture.yaml").read_text(encoding="utf-8"))
    return RebalanceConstraints.from_mapping(raw)


def quotes(
    prices: dict[str, float] | None = None, *, at: datetime = NOW, age: timedelta | None = None
) -> dict[str, PriceQuote]:
    stamp = at - (age if age is not None else timedelta(minutes=1))
    return {s: PriceQuote(s, p, stamp, "mid") for s, p in (prices or PRICES).items()}


def asset(symbol: str, *, fractionable: bool = True, tradable: bool = True) -> AssetInfo:
    return AssetInfo(symbol, "us_equity", "active", tradable, fractionable)


def job(
    targets: dict[str, float] | None = None,
    *,
    prices: dict[str, float] | None = None,
    limits: RebalanceConstraints | None = None,
    at: datetime = NOW,
) -> RebalanceJob:
    return RebalanceJob(
        strategy=STRATEGY,
        rebalance_date=DECISION,
        targets=dict(targets if targets is not None else CEILING_SAFE_TARGETS),
        quotes=quotes(prices, at=at),
        constraints=limits or constraints(),
    )


@dataclass(frozen=True)
class Flags:
    """The three safety flags the executor re-reads (``AppSettings`` has the same attributes)."""

    trading_mode: TradingMode = TradingMode.PAPER
    enable_order_submission: bool = True
    allow_live_trading: bool = False


class FakeGateway:
    def __init__(
        self,
        *,
        cash: float = 5000.0,
        positions: dict[str, Decimal] | None = None,
        marks: dict[str, float] | None = None,
        assets: dict[str, AssetInfo] | None = None,
    ) -> None:
        self.cash = cash
        self.buying_power: float | None = None  # None: equal to cash (a plain cash account)
        self.positions: dict[str, Decimal] = dict(positions or {})
        self.marks = dict(marks or PRICES)
        self.assets = assets or {s: asset(s) for s in UNIVERSE}
        self.orders: dict[str, FractionalBrokerOrder] = {}
        self.sent: list[FractionalOrderRequest] = []
        self.calls: list[str] = []
        self.market_open = True
        self.trading_blocked = False
        self.rate_limit_sends = 0
        self.unknown_next_send: Literal["lost", "created"] | None = None
        self.reject_next_send: str | None = None
        self.lookup_error: BrokerError | None = None
        self.now = NOW
        self._ids = 0
        self.short_symbol: str | None = None

    # ------------------------------------------------------------ FractionalGateway

    def read_asset(self, symbol: str) -> AssetInfo:
        self.calls.append(f"read_asset:{symbol}")
        return self.assets[symbol]

    def send_fractional_order(self, order_request: FractionalOrderRequest) -> FractionalBrokerOrder:
        self.calls.append(f"send:{order_request.client_order_id}")
        self.sent.append(order_request)
        if self.rate_limit_sends > 0:
            self.rate_limit_sends -= 1
            raise BrokerRateLimited("HTTP 429", status_code=429)
        assert order_request.time_in_force == "day"
        assert order_request.extended_hours is False
        if order_request.client_order_id in self.orders:
            raise OrderRejected("client_order_id must be unique", duplicate_client_order_id=True)
        if self.reject_next_send is not None:
            reason, self.reject_next_send = self.reject_next_send, None
            raise OrderRejected(reason, duplicate_client_order_id=False)
        self._ids += 1
        order = FractionalBrokerOrder(
            broker_order_id=f"b-{self._ids}",
            client_order_id=order_request.client_order_id,
            symbol=order_request.symbol,
            side=order_request.side,
            qty=order_request.qty,
            notional=order_request.notional,
            filled_qty=Decimal(0),
            filled_avg_price=None,
            status=BrokerOrderStatus.ACCEPTED,
            submitted_at=self.now,
            updated_at=self.now,
        )
        outcome, self.unknown_next_send = self.unknown_next_send, None
        if outcome != "lost":
            self.orders[order.client_order_id] = order
        if outcome is not None:
            raise SubmitOutcomeUnknown("timeout after send")
        return order

    def lookup_fractional_order(self, client_order_id: str) -> FractionalBrokerOrder | None:
        self.calls.append(f"lookup:{client_order_id}")
        if self.lookup_error is not None:
            raise self.lookup_error
        return self.orders.get(client_order_id)

    def get_account_snapshot(self) -> AccountSnapshot:
        self.calls.append("snapshot")
        positions = []
        for symbol in sorted(self.positions):
            qty = float(self.positions[symbol])
            mark = self.marks[symbol]
            side: Literal["long", "short"] = "long"
            if symbol == self.short_symbol:
                qty, side = -qty, "short"
            positions.append(
                PositionSnapshot(
                    symbol=symbol,
                    qty=qty,
                    side=side,
                    avg_entry_price=mark,
                    market_value=qty * mark,
                    cost_basis=qty * mark,
                    unrealized_pl=0.0,
                    unrealized_plpc=0.0,
                    current_price=mark,
                    asset_class="us_equity",
                )
            )
        long_value = sum(float(q) * self.marks[s] for s, q in self.positions.items())
        if self.market_open:
            next_close, next_open = self.now + timedelta(hours=6), self.now + timedelta(days=1)
        else:
            next_open, next_close = self.now + timedelta(hours=1), self.now + timedelta(hours=7)
        return AccountSnapshot(
            account_number_masked="****0042",
            status="ACTIVE",
            currency="USD",
            equity=self.cash + long_value,
            last_equity=self.cash + long_value,
            cash=self.cash,
            buying_power=self.cash if self.buying_power is None else self.buying_power,
            long_market_value=long_value,
            pattern_day_trader=None,
            trading_blocked=self.trading_blocked,
            account_blocked=False,
            trade_suspended_by_user=False,
            market_is_open=self.market_open,
            next_open=next_open,
            next_close=next_close,
            as_of=self.now,
            positions=tuple(positions),
        )

    # ------------------------------------------------------------ test controls

    def fill(
        self,
        client_order_id: str,
        price: float,
        *,
        qty: Decimal | None = None,
        status: BrokerOrderStatus = BrokerOrderStatus.FILLED,
    ) -> None:
        """Fill (part of) an order at ``price`` and move positions and cash accordingly."""
        order = self.orders[client_order_id]
        if qty is None:
            if order.qty is not None:
                qty = order.qty - order.filled_qty
            else:
                assert order.notional is not None
                qty = quantize_down(order.notional / Decimal(repr(price)), 9) - order.filled_qty
        total = order.filled_qty + qty
        prior_value = float(order.filled_qty) * (order.filled_avg_price or 0.0)
        avg = (prior_value + float(qty) * price) / float(total)
        sign = 1 if order.side is OrderSide.BUY else -1
        new_qty = self.positions.get(order.symbol, Decimal(0)) + sign * qty
        if new_qty == 0:
            self.positions.pop(order.symbol, None)
        else:
            self.positions[order.symbol] = new_qty
        self.cash -= sign * float(qty) * price
        self.orders[client_order_id] = replace(
            order, filled_qty=total, filled_avg_price=avg, status=status, updated_at=self.now
        )

    def set_status(self, client_order_id: str, status: BrokerOrderStatus) -> None:
        order = self.orders[client_order_id]
        self.orders[client_order_id] = replace(order, status=status, updated_at=self.now)

    def fill_all(self, prices: dict[str, float] | None = None) -> None:
        for cid, order in list(self.orders.items()):
            if order.status in (BrokerOrderStatus.ACCEPTED, BrokerOrderStatus.PARTIALLY_FILLED):
                self.fill(cid, (prices or self.marks)[order.symbol])

    def send_count(self) -> int:
        return sum(1 for c in self.calls if c.startswith("send:"))
