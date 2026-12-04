"""Immutable research evidence and causal rolling-origin folds; no execution adapter."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator


def _printable(value: str) -> str:
    if not value.isprintable():
        raise ValueError("names must contain only printable characters")
    return value


Name = Annotated[str, Field(min_length=1, pattern=r"^\S+(?: \S+)*$"), AfterValidator(_printable)]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Commit = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    try:
        return value.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("timestamp cannot be represented in UTC") from exc


class Evidence(BaseModel):
    """Strict scalar/tuple evidence; construction never silently coerces inputs."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        strict=True,
        allow_inf_nan=False,
        revalidate_instances="always",
        ser_json_inf_nan="strings",
    )


class StrategyVersion(Evidence):
    strategy_id: Name
    source_commit: Commit
    specification_sha256: Sha256
    universe_sha256: Sha256
    costs_sha256: Sha256
    dataset_sha256: Sha256


class Feature(Evidence):
    name: Name
    value: float | None
    available_at: datetime | None

    @field_validator("available_at")
    @classmethod
    def aware(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _utc(value)

    @model_validator(mode="after")
    def paired(self) -> Self:
        if (self.value is None) != (self.available_at is None):
            raise ValueError("feature value and availability must both exist or both be missing")
        return self


class Outcome(Evidence):
    execution_at: datetime
    ended_at: datetime
    available_at: datetime
    net_return: float

    @field_validator("execution_at", "ended_at", "available_at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        return _utc(value)

    @model_validator(mode="after")
    def chronological(self) -> Self:
        if not self.execution_at <= self.ended_at <= self.available_at:
            raise ValueError("outcome chronology must be execution <= end <= availability")
        return self

    @property
    def profitable(self) -> bool:
        return self.net_return > 0


class Opportunity(Evidence):
    strategy: StrategyVersion
    symbol: Annotated[str, Field(min_length=1, pattern=r"^[A-Z][A-Z0-9.\-]*$")]
    information_start: datetime
    decision_at: datetime
    features: tuple[Feature, ...]
    disposition: Literal["eligible", "rejected", "unscorable", "unfillable"]
    reason: Name | None
    outcome: Outcome | None

    @field_validator("information_start", "decision_at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        return _utc(value)

    @model_validator(mode="after")
    def causal(self) -> Self:
        if self.information_start > self.decision_at:
            raise ValueError("information window starts after decision")
        names = [feature.name for feature in self.features]
        if len(names) != len(set(names)):
            raise ValueError("duplicate feature names")
        if any(
            feature.available_at is not None and feature.available_at > self.decision_at
            for feature in self.features
        ):
            raise ValueError("future feature availability")
        if any(
            feature.available_at is not None and feature.available_at < self.information_start
            for feature in self.features
        ):
            raise ValueError("feature availability precedes declared information window")
        if self.disposition == "eligible":
            if not self.features or any(feature.value is None for feature in self.features):
                raise ValueError("eligible opportunity requires complete features")
            if self.reason is not None:
                raise ValueError("eligible opportunity cannot have an exclusion reason")
        elif self.reason is None:
            raise ValueError("excluded opportunity requires an explicit reason")
        if self.outcome is not None and self.outcome.execution_at <= self.decision_at:
            raise ValueError("execution must be strictly after decision")
        return self

    @property
    def event_id(self) -> str:
        identity = {
            "strategy": self.strategy.model_dump(mode="json"),
            "symbol": self.symbol,
            "decision_at": self.decision_at.isoformat(),
        }
        encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    @property
    def interval_end(self) -> datetime:
        return self.decision_at if self.outcome is None else self.outcome.ended_at


class EventLedger(Evidence):
    schema_version: Literal["meta_event_ledger_v1"]
    events: tuple[Opportunity, ...]

    @model_validator(mode="after")
    def unique(self) -> Self:
        identities = [event.event_id for event in self.events]
        if len(set(identities)) != len(identities):
            raise ValueError("duplicate event identity")
        versions: dict[str, StrategyVersion] = {}
        for event in self.events:
            key = event.strategy.strategy_id
            if key in versions and versions[key] != event.strategy:
                raise ValueError("conflicting strategy version under one identifier")
            versions[key] = event.strategy
        ordered = tuple(sorted(self.events, key=lambda event: (event.decision_at, event.event_id)))
        object.__setattr__(self, "events", ordered)
        return self


class FoldWindow(Evidence):
    train_start: datetime
    fit_cutoff: datetime
    test_start: datetime
    test_end: datetime
    session_starts: tuple[datetime, ...]
    embargo_sessions: Annotated[int, Field(ge=0)]

    @field_validator("train_start", "fit_cutoff", "test_start", "test_end")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        return _utc(value)

    @field_validator("session_starts")
    @classmethod
    def sessions(cls, values: tuple[datetime, ...]) -> tuple[datetime, ...]:
        normalized = tuple(_utc(value) for value in values)
        if not normalized or tuple(sorted(set(normalized))) != normalized:
            raise ValueError("session starts must be nonempty, strictly ordered and unique")
        return normalized

    @model_validator(mode="after")
    def chronological(self) -> Self:
        if not self.train_start < self.fit_cutoff <= self.test_start < self.test_end:
            raise ValueError("invalid fold chronology")
        if self.test_start not in self.session_starts:
            raise ValueError("test start must be a supplied session start")
        if self.session_starts.index(self.test_start) < self.embargo_sessions:
            raise ValueError("insufficient prior sessions for embargo")
        return self

    @property
    def embargo_boundary(self) -> datetime:
        index = self.session_starts.index(self.test_start) - self.embargo_sessions
        return self.session_starts[index]


ExclusionReason = Literal["disposition", "missing_outcome", "late_outcome", "embargo", "overlap"]


class Exclusion(Evidence):
    event: Opportunity
    reason: ExclusionReason


class ResearchFold(Evidence):
    training: tuple[Opportunity, ...]
    testing: tuple[Opportunity, ...]
    excluded: tuple[Exclusion, ...]


def _exclusion(
    event: Opportunity, window: FoldWindow, testing: tuple[Opportunity, ...]
) -> ExclusionReason | None:
    if event.disposition != "eligible":
        return "disposition"
    if event.outcome is None:
        return "missing_outcome"
    if event.outcome.available_at > window.fit_cutoff:
        return "late_outcome"
    if event.outcome.ended_at >= window.embargo_boundary:
        return "embargo"
    if any(
        event.information_start <= other.interval_end
        and other.information_start <= event.interval_end
        for other in testing
    ):
        return "overlap"
    return None


def select_fold(ledger: EventLedger, window: FoldWindow) -> ResearchFold:
    """Retain all test opportunities; report why each training candidate is excluded."""
    # model_copy/model_construct can bypass Pydantic validation even for frozen models.
    ledger = EventLedger.model_validate_json(ledger.model_dump_json())
    window = FoldWindow.model_validate_json(window.model_dump_json())
    testing = tuple(
        event for event in ledger.events if window.test_start <= event.decision_at < window.test_end
    )
    training: list[Opportunity] = []
    excluded: list[Exclusion] = []
    for event in ledger.events:
        if not window.train_start <= event.decision_at < window.fit_cutoff:
            continue
        reason = _exclusion(event, window, testing)
        if reason is None:
            training.append(event)
        else:
            excluded.append(Exclusion(event=event, reason=reason))
    return ResearchFold(training=tuple(training), testing=testing, excluded=tuple(excluded))
