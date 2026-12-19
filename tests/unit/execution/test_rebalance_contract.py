"""Fractional order contract, rebalance client ids, constraints parsing, slippage and fee math."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from rebalance_support import FEES, NOW, constraints
from semiedge.broker.account import BrokerDataError
from semiedge.broker.fractional import (
    AssetInfo,
    FractionalBrokerOrder,
    FractionalOrderRequest,
    fractional_local_status,
)
from semiedge.broker.gateway import BrokerOrderStatus, UnmappableBrokerStatus
from semiedge.execution.client_ids import (
    MAX_LENGTH,
    make_client_order_id,
    make_rebalance_client_order_id,
    parse_client_order_id,
    parse_rebalance_client_order_id,
    rebalance_namespace,
)
from semiedge.execution.rebalancer import (
    PriceQuote,
    RebalanceConstraints,
    RebalanceInputError,
    RebalanceOrderIntent,
    RegulatoryFeeSchedule,
    RetryPolicy,
    estimate_regulatory_fees,
    slippage_bps,
)
from semiedge.risk.types import OrderSide

NS = rebalance_namespace("factor_etf_v1")
CID = make_rebalance_client_order_id(NS, date(2026, 12, 31), "QUAL")


# ------------------------------------------------------------------ client order ids


def test_rebalance_client_id_is_deterministic_and_within_48_characters() -> None:
    assert f"se1-{NS}-rb-20261231-QUAL-1" == CID
    assert make_rebalance_client_order_id(NS, date(2026, 12, 31), "QUAL") == CID
    longest = make_rebalance_client_order_id(NS, date(2026, 12, 31), "ABCDEFGH.J", attempt=99)
    assert len(longest) <= MAX_LENGTH == 48


def test_rebalance_client_id_carries_no_side() -> None:
    """F-1252: one id per (strategy, date, symbol), so a side flip still hits the duplicate."""
    assert "-rs-" not in CID
    assert parse_rebalance_client_order_id(f"se1-{NS}-rs-20261231-QUAL-1") is None


def test_rebalance_namespace_is_per_strategy_and_independent_of_local_state() -> None:
    assert rebalance_namespace("factor_etf_v1") == NS
    assert rebalance_namespace("factor_ranker_v2") != NS
    for bad in ("", "Factor", "1x", "a" * 33, None):
        with pytest.raises(ValueError, match="strategy"):
            rebalance_namespace(bad)  # type: ignore[arg-type]


def test_rebalance_ids_round_trip_and_stay_foreign_to_the_engine_parser() -> None:
    parsed = parse_rebalance_client_order_id(CID)
    assert parsed is not None
    assert (parsed.namespace, parsed.rebalance_date, parsed.symbol, parsed.attempt) == (
        NS,
        date(2026, 12, 31),
        "QUAL",
        1,
    )
    assert parse_client_order_id(CID) is None  # the engine treats these as foreign ids
    engine_id = make_client_order_id(NS, "entry", date(2026, 12, 31), "QUAL", 1)
    assert parse_rebalance_client_order_id(engine_id) is None


@pytest.mark.parametrize(
    "value",
    [
        f"se1-{NS}-rb-20261231-QUAL-01",
        f"se1-{NS}-rx-20261231-QUAL-1",
        f"se1-{NS}-rb-20261331-QUAL-1",
        f"se1-{NS}-rb-20261231-qual-1",
        f"se1-{NS}-rb-20261231-QUAL",
        "x" * 49,
        42,
    ],
)
def test_non_canonical_rebalance_ids_do_not_parse(value: object) -> None:
    assert parse_rebalance_client_order_id(value) is None


@pytest.mark.parametrize(
    ("args", "match"),
    [
        (("ABCDEFGH", date(2026, 1, 2), "QUAL", 1), "namespace"),
        ((NS, datetime(2026, 1, 2, tzinfo=UTC), "QUAL", 1), "date"),
        ((NS, "2026-01-02", "QUAL", 1), "date"),
        ((NS, date(2026, 1, 2), "QUAL1234567", 1), "symbol"),
        ((NS, date(2026, 1, 2), "QUAL", 100), "attempt"),
    ],
)
def test_rebalance_client_id_inputs_are_strict(args: tuple[object, ...], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        make_rebalance_client_order_id(*args)  # type: ignore[arg-type]


# ------------------------------------------------------------------ order request contract


def request(**overrides: object) -> FractionalOrderRequest:
    fields: dict[str, object] = {
        "client_order_id": CID,
        "symbol": "QUAL",
        "side": OrderSide.BUY,
        "qty": None,
        "notional": Decimal("123.45"),
    }
    fields.update(overrides)
    return FractionalOrderRequest(**fields)  # type: ignore[arg-type]


def test_valid_fractional_requests_are_day_market_orders() -> None:
    assert request().time_in_force == "day"
    assert request(qty=Decimal("1.123456789"), notional=None).order_type == "market"
    assert request(side=OrderSide.SELL, qty=Decimal("2"), notional=None).extended_hours is False


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"time_in_force": "opg"}, "never opg"),
        ({"time_in_force": "gtc"}, "never opg"),
        ({"time_in_force": "cls"}, "never opg"),
        ({"order_type": "limit"}, "market"),
        ({"extended_hours": True}, "extended-hours"),
        ({"qty": Decimal(1)}, "exactly one"),
        ({"notional": None}, "exactly one"),
        ({"notional": Decimal("0.99")}, "at least"),
        ({"notional": Decimal("10.001")}, "2 decimal"),
        ({"notional": 10.0}, "Decimal"),
        ({"qty": Decimal("1.0000000001"), "notional": None}, "9 decimal"),
        ({"qty": Decimal(0), "notional": None}, "positive"),
        ({"qty": Decimal("NaN"), "notional": None}, "positive"),
        ({"side": OrderSide.SELL}, "BUY orders"),
        ({"side": "buy"}, "OrderSide"),
        ({"symbol": "VLUE"}, "symbol differs"),
        ({"client_order_id": "x" * 49}, "48"),
        ({"client_order_id": ""}, "48"),
    ],
)
def test_order_request_refuses_anything_alpaca_or_policy_forbids(
    overrides: dict[str, object], match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        request(**overrides)


def broker_order(**overrides: object) -> FractionalBrokerOrder:
    fields: dict[str, object] = {
        "broker_order_id": "b-1",
        "client_order_id": CID,
        "symbol": "QUAL",
        "side": OrderSide.BUY,
        "qty": Decimal("2"),
        "notional": None,
        "filled_qty": Decimal("0"),
        "filled_avg_price": None,
        "status": BrokerOrderStatus.ACCEPTED,
        "submitted_at": NOW,
        "updated_at": NOW,
    }
    fields.update(overrides)
    return FractionalBrokerOrder(**fields)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "overrides",
    [
        {"filled_qty": Decimal("2.5"), "filled_avg_price": 10.0},
        {"filled_qty": Decimal("1")},
        {"filled_qty": Decimal("-1")},
        {"filled_avg_price": -1.0, "filled_qty": Decimal(1)},
        {"filled_avg_price": float("inf"), "filled_qty": Decimal(1)},
        {"status": BrokerOrderStatus.FILLED},
        {"status": "filled"},
        {"qty": None},
        {"notional": Decimal("5")},
        {"updated_at": datetime(2027, 1, 4, 14, 35)},  # noqa: DTZ001 - naive on purpose
        {"broker_order_id": ""},
        {"side": "buy"},
    ],
)
def test_malformed_broker_orders_raise_broker_data_error(overrides: dict[str, object]) -> None:
    with pytest.raises(BrokerDataError):
        broker_order(**overrides)


@pytest.mark.parametrize(
    ("status", "local"),
    [
        (BrokerOrderStatus.NEW, "accepted"),
        (BrokerOrderStatus.PENDING_NEW, "accepted"),
        (BrokerOrderStatus.HELD, "accepted"),
        (BrokerOrderStatus.ACCEPTED, "accepted"),
        (BrokerOrderStatus.CANCELED, "canceled"),
        (BrokerOrderStatus.EXPIRED, "expired"),
        (BrokerOrderStatus.REJECTED, "rejected"),
        (BrokerOrderStatus.PENDING_CANCEL, "cancel_pending"),
    ],
)
def test_broker_status_mapping(status: BrokerOrderStatus, local: str) -> None:
    assert fractional_local_status(broker_order(status=status)) == local


def test_fill_statuses_map_and_unexpected_statuses_block() -> None:
    filled = broker_order(
        status=BrokerOrderStatus.FILLED, filled_qty=Decimal(2), filled_avg_price=10.0
    )
    assert fractional_local_status(filled) == "filled"
    done = broker_order(
        status=BrokerOrderStatus.DONE_FOR_DAY, filled_qty=Decimal(2), filled_avg_price=10.0
    )
    assert fractional_local_status(done) == "expired"
    for status in (BrokerOrderStatus.REPLACED, BrokerOrderStatus.OTHER):
        with pytest.raises(UnmappableBrokerStatus):
            fractional_local_status(broker_order(status=status))
    with pytest.raises(UnmappableBrokerStatus):
        fractional_local_status(broker_order(status=BrokerOrderStatus.DONE_FOR_DAY))


@pytest.mark.parametrize(
    "fields",
    [
        ("QUAL", "us_equity", "active", 1, True),  # a truthy int is not a boolean (F-009)
        ("QUAL", "us_equity", "active", True, "true"),
        ("QUAL", "us_equity", "halted", True, True),
        ("qual", "us_equity", "active", True, True),
        ("QUAL", "", "active", True, True),
    ],
)
def test_asset_flags_are_parsed_strictly(fields: tuple[object, ...]) -> None:
    with pytest.raises(BrokerDataError):
        AssetInfo(*fields)  # type: ignore[arg-type]


def test_options_and_crypto_assets_can_never_trade() -> None:
    assert AssetInfo("QUAL", "us_equity", "active", True, True).can_trade
    assert not AssetInfo("QUAL", "us_option", "active", True, True).can_trade
    assert not AssetInfo("BTCUSD", "crypto", "active", True, True).can_trade
    assert not AssetInfo("QUAL", "us_equity", "inactive", True, True).can_trade


def test_intent_refuses_opg_and_inconsistent_sizes() -> None:
    base: dict[str, object] = {
        "symbol": "QUAL",
        "side": OrderSide.BUY,
        "qty": None,
        "notional": Decimal("10"),
        "fractional": True,
        "reference_price": 100.0,
        "reference_as_of": NOW,
        "reference_source": "mid",
        "position_qty_before": Decimal(0),
        "estimated_value": 10.0,
        "reason": "drift",
    }
    RebalanceOrderIntent(**base)  # type: ignore[arg-type]
    for bad in (
        {"time_in_force": "opg"},
        {"qty": Decimal(1)},
        {"fractional": False},
        {"side": OrderSide.SELL},
        {"notional": None, "qty": Decimal("1.5"), "fractional": False},
        {"extended_hours": True},
    ):
        with pytest.raises(ValueError, match=r".+"):
            RebalanceOrderIntent(**(base | bad))  # type: ignore[arg-type]


# ------------------------------------------------------------------ constraints


def mapping(**overrides: object) -> dict[str, object]:
    raw: dict[str, object] = {
        "max_positions": 4,
        "max_position_pct": 0.25,
        "max_gross_exposure_pct": 0.75,
        "drift_threshold_pct": 0.02,
        "min_trade_notional": 10,
        "cash_buffer_pct": 0.005,
        "max_quote_age_seconds": 900,
        "allow_fractional_shares": True,
        "allow_leverage": False,
        "allow_short_selling": False,
        "allow_options": False,
        "allow_extended_hours": False,
    }
    raw.update(overrides)
    return raw


def test_constraints_from_mapping_accepts_the_complete_schema() -> None:
    parsed = RebalanceConstraints.from_mapping(mapping())
    assert parsed.min_trade_notional == 10.0
    assert parsed.max_quote_age == timedelta(seconds=900)


@pytest.mark.parametrize(
    "overrides",
    [
        {"allow_leverage": True},
        {"allow_short_selling": "false"},
        {"allow_options": None},
        {"allow_extended_hours": 0},
        {"surprise": 1},
        {"max_gross_exposure_pct": 1.5},  # leverage
        {"max_position_pct": 0.8},  # above gross
        {"max_positions": 0},
        {"max_positions": 2.0},
        {"min_trade_notional": 0.5},  # below Alpaca's $1 minimum
        {"drift_threshold_pct": True},
        {"cash_buffer_pct": 0.5},
        {"max_quote_age_seconds": 0},
        {"max_quote_age_seconds": float("inf")},
        {"allow_fractional_shares": "yes"},
    ],
)
def test_constraints_refuse_unsafe_or_malformed_values(overrides: dict[str, object]) -> None:
    with pytest.raises(RebalanceInputError) as info:
        RebalanceConstraints.from_mapping(mapping(**overrides))
    assert info.value.code == "invalid_constraints"


def test_constraints_require_every_key() -> None:
    raw = mapping()
    del raw["allow_options"]
    with pytest.raises(RebalanceInputError, match="missing keys"):
        RebalanceConstraints.from_mapping(raw)


def test_constraints_dataclass_validates_directly() -> None:
    assert constraints().max_positions == 4
    with pytest.raises(RebalanceInputError):
        constraints(max_quote_age=timedelta(0))


def test_quotes_are_validated() -> None:
    for fields in (
        ("QUAL", 0.0, NOW, "mid"),
        ("QUAL", float("nan"), NOW, "mid"),
        ("QUAL", 10.0, datetime(2027, 1, 4), "mid"),  # noqa: DTZ001 - naive on purpose
        ("QUAL", 10.0, NOW, "vwap"),
        ("qual", 10.0, NOW, "mid"),
    ):
        with pytest.raises(RebalanceInputError):
            PriceQuote(*fields)  # type: ignore[arg-type]


def test_retry_policy_is_bounded() -> None:
    for bad in (
        {"max_attempts": 0},
        {"max_attempts": 11},
        {"max_delay_seconds": 61.0},
        {"max_delay_seconds": -5.0},  # F-1256: sleep(-5.0) was accepted
        {"base_delay_seconds": -1.0},
    ):
        with pytest.raises(ValueError, match=r".+"):
            RetryPolicy(**bad)  # type: ignore[arg-type]


# ------------------------------------------------------------------ slippage and fees


def test_slippage_sign_is_a_cost_for_both_sides() -> None:
    assert slippage_bps(OrderSide.BUY, 100.0, 100.10) == pytest.approx(10.0)
    assert slippage_bps(OrderSide.SELL, 50.0, 49.95) == pytest.approx(10.0)
    assert slippage_bps(OrderSide.BUY, 100.0, 99.90) == pytest.approx(-10.0)
    assert slippage_bps(OrderSide.SELL, 50.0, 50.05) == pytest.approx(-10.0)


def test_fee_estimates_apply_sec_and_taf_to_sells_only_and_round_up() -> None:
    assert estimate_regulatory_fees(OrderSide.BUY, Decimal(100), 50.0, FEES) == (
        0.0,
        0.0,
        pytest.approx(0.0003),
    )
    sec, taf, cat = estimate_regulatory_fees(OrderSide.SELL, Decimal(100), 50.0, FEES)
    assert sec == 0.11  # 5000 * 20.60e-6 = 0.103 -> rounded up to the cent
    assert taf == 0.02  # 100 * 0.000195 = 0.0195 -> 0.02
    assert cat == pytest.approx(0.0003)
    _, capped, _ = estimate_regulatory_fees(OrderSide.SELL, Decimal(1_000_000), 1.0, FEES)
    assert capped == 9.79


def test_fee_schedule_is_validated() -> None:
    with pytest.raises(ValueError, match="label"):
        RegulatoryFeeSchedule("", 0.0, 0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="cat_per_share"):
        RegulatoryFeeSchedule("x", 0.0, 0.0, 0.0, -1.0)
