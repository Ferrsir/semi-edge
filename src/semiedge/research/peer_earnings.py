"""Price-free evidence checks and immutable observations for peer_earnings_v1.

This validates a supplied evidence contract, not a vendor's truth or licensing.
No return reader, model, network client or order client belongs in this module.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

from semiedge.data.calendar import TradingCalendar

VERSION = "peer_earnings_v1"
HISTORICAL_IMPORT_BEFORE = datetime(2026, 11, 28, 5, tzinfo=UTC)
HISTORICAL_IMPORT_START = datetime(2023, 1, 3, 5, tzinfo=UTC)
GROUPS: tuple[tuple[str, ...], ...] = (
    ("NVDA", "AMD", "INTC"),
    ("AVGO", "MRVL", "ANET"),
    ("AMAT", "LRCX", "KLAC", "ASML"),
    ("CDNS", "SNPS"),
    ("VRT", "SMCI"),
    ("MU",),
    ("TSM",),
)
PAIRS = frozenset((a, b) for group in GROUPS for a in group for b in group if a != b)


class EvidenceModel(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", strict=True, allow_inf_nan=False, str_strip_whitespace=True
    )

    @field_validator("*", mode="after")
    @classmethod
    def aware_times(cls, value: object) -> object:
        values = value if isinstance(value, tuple) else (value,)
        for item in values:
            if isinstance(item, datetime) and (item.tzinfo is None or item.utcoffset() is None):
                raise ValueError("timestamps must be timezone-aware")
        return value


class Evidence(EvidenceModel):
    """Archived evidence availability must be established outside this adapter."""

    source: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    available_at: datetime


class Announcement(EvidenceModel):
    symbol: str = Field(pattern=r"^[A-Z]+$")
    fiscal_period: str = Field(min_length=1)
    published_at: datetime
    reported_eps: float
    estimated_eps: float
    reported_basis: str = Field(min_length=1)
    estimated_basis: str = Field(min_length=1)
    consensus_snapshot_at: datetime
    release: Evidence
    consensus: Evidence


class PeerCalendar(EvidenceModel):
    symbol: str = Field(pattern=r"^[A-Z]+$")
    evidence: Evidence
    coverage_from: datetime
    coverage_through: datetime
    published_reports: tuple[datetime, ...]
    next_report_at: datetime


class Observation(EvidenceModel):
    announcement: Announcement
    peer_calendar: PeerCalendar
    decision_at: datetime
    # An import today must never pretend it was logged forward at the release.
    origin: Literal["historical_import", "forward_observation"]


class Assessment(EvidenceModel):
    event_id: str
    reaction_session: date
    entry_session: date
    exit_session: date
    reasons: tuple[str, ...]

    @property
    def eligible(self) -> bool:
        return not self.reasons


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def assess(observation: Observation) -> Assessment:
    """Return every input exclusion; eligibility does not mean the price gate passed."""
    a, peer = observation.announcement, observation.peer_calendar
    cal = TradingCalendar("XNYS")
    day = a.published_at.astimezone(ZoneInfo("America/New_York")).date()
    while not cal.is_session(day) or cal.session_close(day) <= a.published_at:
        day += timedelta(days=1)
    entry = cal.next_session(day)
    exit_day = entry
    for _ in range(4):
        exit_day = cal.next_session(exit_day)
    decision = cal.session_close(day) + timedelta(minutes=15)
    local = a.published_at.astimezone(ZoneInfo("America/New_York"))
    quarter_start = datetime(
        local.year, ((local.month - 1) // 3) * 3 + 1, 1, tzinfo=ZoneInfo("America/New_York")
    )
    checks = [
        ((a.symbol, peer.symbol) not in PAIRS, "unsupported_pair"),
        (observation.decision_at != decision, "wrong_decision_clock"),
        (a.reported_basis != a.estimated_basis, "eps_basis_mismatch"),
        (a.release.available_at < a.published_at, "release_available_before_publication"),
        (a.release.available_at > decision, "release_unavailable"),
        (a.consensus_snapshot_at >= a.published_at, "consensus_not_preannouncement"),
        (
            not a.consensus_snapshot_at <= a.consensus.available_at < a.published_at,
            "consensus_unavailable_before_publication",
        ),
        (peer.evidence.available_at > decision, "calendar_unavailable"),
        (
            not peer.coverage_from
            <= quarter_start
            <= cal.session_close(day)
            <= peer.coverage_through,
            "incomplete_peer_coverage",
        ),
        (peer.coverage_through > peer.evidence.available_at, "coverage_claims_future_observations"),
        (len(set(peer.published_reports)) != len(peer.published_reports), "duplicate_peer_reports"),
        (
            any(t > decision or t < peer.coverage_from for t in peer.published_reports),
            "peer_report_outside_coverage",
        ),
        (
            any(quarter_start <= t <= decision for t in peer.published_reports),
            "peer_already_reported",
        ),
        (peer.next_report_at <= cal.session_close(exit_day), "peer_earnings_before_exit"),
    ]
    reasons = tuple(reason for failed, reason in checks if failed)
    return Assessment(
        event_id=_digest([VERSION, a.symbol, a.fiscal_period, peer.symbol]),
        reaction_session=day,
        entry_session=entry,
        exit_session=exit_day,
        reasons=reasons,
    )


def record(directory: Path, observation: Observation) -> Path:
    """Exclusive-create one observation; any repeated identity refuses, never overwrites.

    Receipts record actual UTC capture time and keep rejected observations too.
    The journal is local evidence, not a tamper-proof database or a running collector.
    """
    captured = _utc_now()
    assessment = assess(observation)
    if captured < observation.announcement.release.available_at:
        raise ValueError("cannot capture evidence before its availability")
    if captured < observation.announcement.consensus.available_at:
        raise ValueError("cannot capture evidence before its availability")
    if captured < observation.peer_calendar.evidence.available_at:
        raise ValueError("cannot capture evidence before its availability")
    payload = {
        "version": VERSION,
        "historical_import_before": HISTORICAL_IMPORT_BEFORE.isoformat(),
        "historical_import_start": HISTORICAL_IMPORT_START.isoformat(),
        "captured_at": captured.isoformat(),
        "decision_usable": assessment.eligible and _origin_usable(observation, captured),
        "observation": observation.model_dump(mode="json"),
        "assessment": assessment.model_dump(mode="json"),
    }
    envelope = {"payload": payload, "sha256": _digest(payload)}
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{assessment.event_id}.json"
    with path.open("xb") as stream:
        stream.write(_canonical(envelope) + b"\n")
    return path


def read_receipt(path: Path, *, expected_sha256: str | None = None) -> tuple[Observation, bool]:
    """Verify checksum, identity and derived assessment before returning an observation."""
    raw = path.read_bytes()
    if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("journal differs from expected manifest hash")
    envelope = json.loads(raw)
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "sha256"}:
        raise ValueError("invalid journal envelope")
    if raw != _canonical(envelope) + b"\n":
        raise ValueError("noncanonical journal bytes")
    payload = envelope["payload"]
    if _digest(payload) != envelope["sha256"]:
        raise ValueError("journal checksum mismatch")
    if (
        not isinstance(payload, dict)
        or set(payload)
        != {
            "version",
            "historical_import_before",
            "historical_import_start",
            "captured_at",
            "decision_usable",
            "observation",
            "assessment",
        }
        or payload["version"] != VERSION
        or payload["historical_import_before"] != HISTORICAL_IMPORT_BEFORE.isoformat()
        or payload["historical_import_start"] != HISTORICAL_IMPORT_START.isoformat()
    ):
        raise ValueError("invalid journal payload")
    observation = Observation.model_validate_json(_canonical(payload["observation"]))
    assessment = assess(observation)
    if assessment.model_dump(mode="json") != payload["assessment"]:
        raise ValueError("journal assessment mismatch")
    if not re.fullmatch(r"[0-9a-f]{64}\.json", path.name) or path.stem != assessment.event_id:
        raise ValueError("journal filename mismatch")
    captured = datetime.fromisoformat(payload["captured_at"])
    if captured.tzinfo is None or captured.utcoffset() is None:
        raise ValueError("capture time must be timezone-aware")
    if captured < max(
        observation.announcement.release.available_at,
        observation.announcement.consensus.available_at,
        observation.peer_calendar.evidence.available_at,
    ):
        raise ValueError("capture precedes evidence")
    usable = assessment.eligible and _origin_usable(observation, captured)
    if type(payload["decision_usable"]) is not bool or payload["decision_usable"] != usable:
        raise ValueError("journal decision usability mismatch")
    return observation, usable


def _origin_usable(observation: Observation, captured: datetime) -> bool:
    if observation.origin == "historical_import":
        return HISTORICAL_IMPORT_START <= observation.decision_at < HISTORICAL_IMPORT_BEFORE
    return captured <= observation.decision_at


def _utc_now() -> datetime:
    return datetime.now(UTC)


def read_record(path: Path) -> Observation:
    """Compatibility reader; decision engines must use read_receipt to retain usability."""
    return read_receipt(path)[0]
