"""Synthetic evidence only: no provider requests, broker clients or model fitting."""

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from semiedge.research.event_ledger import (
    EventLedger,
    Feature,
    FoldWindow,
    Opportunity,
    Outcome,
    StrategyVersion,
    select_fold,
)


def at(day: int) -> datetime:
    return datetime(2026, 11, day, 14, 30, tzinfo=UTC)


def strategy(**changes: str) -> StrategyVersion:
    values = {
        "strategy_id": "synthetic_v1",
        "source_commit": "a" * 40,
        "specification_sha256": "b" * 64,
        "universe_sha256": "c" * 64,
        "costs_sha256": "d" * 64,
        "dataset_sha256": "e" * 64,
    }
    return StrategyVersion(**(values | changes))


def event(day: int = 10, **changes: object) -> Opportunity:
    values: dict[str, object] = {
        "strategy": strategy(),
        "symbol": "TEST",
        "information_start": at(day) - timedelta(days=2),
        "decision_at": at(day),
        "features": (Feature(name="return", value=0.1, available_at=at(day)),),
        "disposition": "eligible",
        "reason": None,
        "outcome": Outcome(
            execution_at=at(day) + timedelta(seconds=1),
            ended_at=at(day) + timedelta(days=1),
            available_at=at(day) + timedelta(days=1),
            net_return=0.01,
        ),
    }
    return Opportunity.model_validate(values | changes)


def ledger(*events: Opportunity) -> EventLedger:
    return EventLedger(schema_version="meta_event_ledger_v1", events=events)


def window(**changes: object) -> FoldWindow:
    # Explicit session list crosses Thanksgiving and the following weekend.
    values: dict[str, object] = {
        "train_start": at(1),
        "fit_cutoff": at(30),
        "test_start": at(30),
        "test_end": at(30) + timedelta(days=2),
        "session_starts": (at(23), at(24), at(25), at(27), at(30)),
        "embargo_sessions": 2,
    }
    return FoldWindow.model_validate(values | changes)


@pytest.mark.safety
def test_future_feature_rejected() -> None:
    with pytest.raises(ValidationError, match="future feature"):
        event(features=(Feature(name="future", value=1.0, available_at=at(11)),))


def test_feature_cannot_precede_declared_information_window() -> None:
    with pytest.raises(ValidationError, match="precedes declared information"):
        event(features=(Feature(name="old", value=1.0, available_at=at(5)),))


def test_frozen_model_copy_cannot_bypass_fold_validation() -> None:
    record = event()
    original = ledger(record)
    invalid = original.model_copy(update={"events": (record, record)})
    with pytest.raises(ValidationError, match="duplicate event"):
        select_fold(invalid, window())
    invalid_window = window().model_copy(update={"embargo_sessions": -1})
    with pytest.raises(ValidationError):
        select_fold(original, invalid_window)


@pytest.mark.parametrize("symbol", ["test", "NVDA ", "NVDA\n"])
def test_noncanonical_symbol_rejected(symbol: str) -> None:
    with pytest.raises(ValidationError):
        event(symbol=symbol)


def test_session_membership_is_checked_with_valid_chronology() -> None:
    with pytest.raises(ValidationError, match="session start"):
        window(fit_cutoff=at(28), test_start=at(29))


def test_unrepresentable_utc_time_has_explicit_validation_error() -> None:
    with pytest.raises(ValidationError, match="represented in UTC"):
        Feature(
            name="old",
            value=1.0,
            available_at=datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=1))),
        )


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity", "1e400"])
def test_json_nonfinite_feature_rejected(raw: str) -> None:
    with pytest.raises(ValidationError):
        Feature.model_validate_json(
            '{"name":"x","value":' + raw + ',"available_at":"2026-11-01T14:30:00Z"}'
        )


def test_constructed_nonfinite_evidence_never_becomes_missing_on_round_trip() -> None:
    malformed = Feature.model_construct(name="bad", value=float("nan"), available_at=None)
    with pytest.raises(ValidationError):
        event(features=(malformed,), disposition="unscorable", reason="invalid input")
    original = event()
    bypass = original.model_copy(
        update={"features": (malformed,), "disposition": "unscorable", "reason": "invalid input"}
    )
    bad_ledger = EventLedger.model_construct(
        schema_version="meta_event_ledger_v1", events=(bypass,)
    )
    with pytest.raises(ValidationError):
        select_fold(bad_ledger, window())


@pytest.mark.parametrize("name", ["\u200b", "name\ufeff", "name\x00"])
def test_invisible_names_do_not_create_new_strategy_identity(name: str) -> None:
    with pytest.raises(ValidationError, match="printable"):
        strategy(strategy_id=name)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True, "1"])
def test_invalid_numeric_feature_rejected(value: object) -> None:
    with pytest.raises(ValidationError):
        Feature.model_validate({"name": "bad", "value": value, "available_at": at(1)})


def test_missing_feature_cannot_be_eligible() -> None:
    missing = Feature(name="missing", value=None, available_at=None)
    with pytest.raises(ValidationError, match="complete features"):
        event(features=(missing,))
    retained = event(features=(missing,), disposition="unscorable", reason="missing input")
    assert ledger(retained).events == (retained,)


@pytest.mark.parametrize(
    "values",
    [
        {"value": None, "available_at": at(1)},
        {"value": 1.0, "available_at": None},
    ],
)
def test_missing_feature_is_explicit(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="both"):
        Feature.model_validate({"name": "test"} | values)


@pytest.mark.parametrize("field", ["decision_at", "information_start"])
def test_naive_timestamp_rejected(field: str) -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        event(**{field: at(1).replace(tzinfo=None)})


@pytest.mark.parametrize("field", ["source_commit", "specification_sha256", "dataset_sha256"])
def test_invalid_provenance_rejected(field: str) -> None:
    with pytest.raises(ValidationError):
        strategy(**{field: "not-a-hash"})


def test_duplicate_features_rejected() -> None:
    feature = Feature(name="same", value=0.0, available_at=at(1))
    with pytest.raises(ValidationError, match="duplicate feature"):
        event(features=(feature, feature))


@pytest.mark.parametrize("disposition", ["rejected", "unscorable", "unfillable"])
def test_excluded_records_require_reason(disposition: str) -> None:
    with pytest.raises(ValidationError, match="explicit reason"):
        event(disposition=disposition)


@pytest.mark.parametrize("reason", ["", " ", " trailing "])
def test_invalid_reason_rejected(reason: str) -> None:
    with pytest.raises(ValidationError):
        event(disposition="rejected", reason=reason)


def test_identity_excludes_labels_features_and_disposition() -> None:
    first = event()
    second = event(outcome=None, features=(), disposition="rejected", reason="synthetic rejection")
    assert first.event_id == second.event_id
    assert first.event_id != event(11).event_id
    assert first.event_id != event(strategy=strategy(dataset_sha256="f" * 64)).event_id
    with pytest.raises(ValidationError, match="duplicate event"):
        ledger(first, second)
    with pytest.raises(ValidationError, match="duplicate event"):
        ledger(first, first)


def test_conflicting_version_under_same_identifier_rejected() -> None:
    with pytest.raises(ValidationError, match="conflicting strategy"):
        ledger(event(), event(11, strategy=strategy(costs_sha256="f" * 64)))


def test_round_trip_is_immutable_canonical_and_strict() -> None:
    evidence = ledger(event(12), event(10))
    assert evidence.events[0].decision_at == at(10)
    assert EventLedger.model_validate_json(evidence.model_dump_json()) == evidence
    with pytest.raises(ValidationError, match="frozen"):
        evidence.events[0].symbol = "OTHER"
    raw = json.loads(evidence.model_dump_json())
    raw["events"][0]["surprise"] = "not accepted"
    with pytest.raises(ValidationError, match="extra_forbidden"):
        EventLedger.model_validate_json(json.dumps(raw))


def test_equivalent_timezones_preserve_identity() -> None:
    original = event()
    shifted = event(decision_at=at(10).astimezone(timezone(timedelta(hours=-6))))
    assert shifted.event_id == original.event_id
    assert shifted.decision_at.tzinfo == UTC


@pytest.mark.safety
def test_delayed_outcome_not_available_for_training() -> None:
    late = event(
        outcome=Outcome(
            execution_at=at(10) + timedelta(seconds=1),
            ended_at=at(11),
            available_at=at(30) + timedelta(seconds=1),
            net_return=-0.1,
        )
    )
    fold = select_fold(ledger(late), window())
    assert not fold.training
    assert fold.excluded[0].reason == "late_outcome"


@pytest.mark.safety
def test_explicit_session_embargo_and_boundary() -> None:
    assert window().embargo_boundary == at(25)
    before = event(23)  # Ends Nov24, before embargo boundary Nov25.
    boundary = event(24)  # Ends exactly at boundary: excluded.
    fold = select_fold(ledger(before, boundary), window())
    assert fold.training == (before,)
    assert fold.excluded[0].event == boundary
    assert fold.excluded[0].reason == "embargo"
    assert window(embargo_sessions=0).embargo_boundary == at(30)


@pytest.mark.safety
def test_shared_information_window_purges_train_event() -> None:
    train = event(10)
    test = event(30, information_start=at(11), outcome=None)
    fold = select_fold(ledger(train, test), window())
    assert not fold.training
    assert fold.testing == (test,)
    assert fold.excluded[0].reason == "overlap"  # Closed intervals touch.


@pytest.mark.parametrize("disposition", ["rejected", "unscorable", "unfillable"])
def test_all_test_opportunities_retained(disposition: str) -> None:
    candidate = event(30, disposition=disposition, reason="synthetic reason", outcome=None)
    fold = select_fold(ledger(candidate), window())
    assert fold.testing == (candidate,)
    assert not fold.training


def test_exclusion_reasons_and_train_window_are_explicit() -> None:
    reject = event(10, disposition="rejected", reason="rejected")
    missing = event(11, outcome=None)
    good = event(12)
    outside = event(1)
    fold = select_fold(ledger(good, missing, reject, outside), window(train_start=at(2)))
    assert fold.training == (good,)
    assert [item.reason for item in fold.excluded] == ["disposition", "missing_outcome"]
    assert not fold.testing


@pytest.mark.parametrize(
    "changes",
    [
        {"session_starts": ()},
        {"session_starts": (at(30), at(27))},
        {"session_starts": (at(30), at(30))},
        {"test_start": at(29)},
        {"embargo_sessions": 5},
        {"embargo_sessions": -1},
        {"embargo_sessions": True},
        {"fit_cutoff": at(30) + timedelta(seconds=1)},
        {"test_end": at(30)},
    ],
)
def test_invalid_fold_fails_closed(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        window(**changes)


def test_execution_and_label_chronology() -> None:
    with pytest.raises(ValidationError, match="strictly after"):
        event(
            outcome=Outcome(
                execution_at=at(10), ended_at=at(11), available_at=at(11), net_return=0.0
            )
        )
    with pytest.raises(ValidationError, match="chronology"):
        Outcome(execution_at=at(10), ended_at=at(12), available_at=at(11), net_return=0.0)
    assert not Outcome(
        execution_at=at(10), ended_at=at(11), available_at=at(11), net_return=0.0
    ).profitable


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True])
def test_invalid_outcome_return_rejected(value: object) -> None:
    with pytest.raises(ValidationError):
        Outcome.model_validate(
            {
                "execution_at": at(10),
                "ended_at": at(11),
                "available_at": at(11),
                "net_return": value,
            }
        )


def test_invalid_information_window_and_empty_eligible_features() -> None:
    with pytest.raises(ValidationError, match="window starts after"):
        event(information_start=at(11))
    with pytest.raises(ValidationError, match="complete features"):
        event(features=())


@pytest.mark.safety
def test_fold_boundary_membership_and_fit_cutoff() -> None:
    # Gap between fitting and testing cannot accidentally enter training.
    train = event(10)
    gap = event(27)
    test = event(30, outcome=None)
    end = event(30, symbol="END", decision_at=at(30) + timedelta(days=2), outcome=None)
    selected = select_fold(ledger(end, gap, train, test), window(fit_cutoff=at(27)))
    assert selected.training == (train,)
    assert selected.testing == (test,)
    assert not selected.excluded


def test_outcome_exactly_available_at_fit_cutoff_is_usable() -> None:
    known = event(
        outcome=Outcome(
            execution_at=at(10) + timedelta(seconds=1),
            ended_at=at(11),
            available_at=at(30),
            net_return=0.1,
        )
    )
    assert select_fold(ledger(known), window()).training == (known,)
