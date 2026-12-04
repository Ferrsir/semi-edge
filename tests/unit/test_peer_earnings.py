"""Synthetic causal-boundary and durable evidence tests; no market observations."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from semiedge.research import peer_earnings as p


def stamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def observation(**changes: object) -> p.Observation:
    decision = stamp("2024-01-08T21:15:00+00:00")
    raw = {
        "announcement": {
            "symbol": "NVDA",
            "fiscal_period": "synthetic-period",
            "published_at": "2024-01-08T13:00:00+00:00",
            "reported_eps": 2.0,
            "estimated_eps": 1.0,
            "reported_basis": "GAAP",
            "estimated_basis": "GAAP",
            "consensus_snapshot_at": "2024-01-07T12:00:00+00:00",
            "release": {
                "source": "synthetic-release",
                "sha256": "a" * 64,
                "available_at": "2024-01-08T13:01:00+00:00",
            },
            "consensus": {
                "source": "synthetic-consensus",
                "sha256": "b" * 64,
                "available_at": "2024-01-07T12:01:00+00:00",
            },
        },
        "peer_calendar": {
            "symbol": "AMD",
            "evidence": {
                "source": "synthetic-calendar",
                "sha256": "c" * 64,
                "available_at": "2024-01-08T21:01:00+00:00",
            },
            "coverage_from": "2024-01-01T05:00:00+00:00",
            "coverage_through": "2024-01-08T21:00:00+00:00",
            "published_reports": [],
            "next_report_at": "2024-02-01T13:00:00+00:00",
        },
        "decision_at": decision.isoformat(),
        "origin": "historical_import",
    }
    # JSON validation intentionally exercises strict timestamp/tuple decoding.
    for dotted, value in changes.items():
        target = raw
        parts = dotted.split("__")
        for part in parts[:-1]:
            target = target[part]  # type: ignore[assignment,index]
        target[parts[-1]] = value
    return p.Observation.model_validate_json(json.dumps(raw))


def test_fixed_groups_and_five_session_clock() -> None:
    assert len(p.PAIRS) == 28
    assert len({s for g in p.GROUPS for s in g}) == 16
    assert not any("MU" in pair or "TSM" in pair for pair in p.PAIRS)
    result = p.assess(observation())
    assert result.eligible
    assert result.reaction_session == date(2024, 1, 8)
    assert result.entry_session == date(2024, 1, 9)
    assert result.exit_session == date(2024, 1, 16)  # MLK holiday is skipped


@pytest.mark.parametrize(
    ("published", "decision", "reaction", "exit_day"),
    [
        ("2024-01-08T21:00:00+00:00", "2024-01-09T21:15:00+00:00", "2024-01-09", "2024-01-17"),
        ("2024-01-13T18:00:00+00:00", "2024-01-16T21:15:00+00:00", "2024-01-16", "2024-01-23"),
        ("2024-11-29T17:59:59+00:00", "2024-11-29T18:15:00+00:00", "2024-11-29", "2024-12-06"),
        ("2024-11-29T18:00:00+00:00", "2024-12-02T21:15:00+00:00", "2024-12-02", "2024-12-09"),
    ],
)
def test_release_boundaries(published: str, decision: str, reaction: str, exit_day: str) -> None:
    result = p.assess(observation(announcement__published_at=published, decision_at=decision))
    assert result.reaction_session == date.fromisoformat(reaction)
    assert result.exit_session == date.fromisoformat(exit_day)
    assert "wrong_decision_clock" not in result.reasons


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"peer_calendar__symbol": "MU"}, "unsupported_pair"),
        ({"peer_calendar__symbol": "NVDA"}, "unsupported_pair"),
        ({"decision_at": "2024-01-08T21:00:00+00:00"}, "wrong_decision_clock"),
        ({"announcement__estimated_basis": "adjusted"}, "eps_basis_mismatch"),
        (
            {"announcement__release__available_at": "2024-01-08T12:59:00+00:00"},
            "release_available_before_publication",
        ),
        (
            {"announcement__release__available_at": "2024-01-08T21:16:00+00:00"},
            "release_unavailable",
        ),
        (
            {"announcement__consensus_snapshot_at": "2024-01-08T13:00:00+00:00"},
            "consensus_not_preannouncement",
        ),
        (
            {"announcement__consensus__available_at": "2024-01-08T13:00:00+00:00"},
            "consensus_unavailable_before_publication",
        ),
        (
            {"announcement__consensus__available_at": "2024-01-07T11:59:00+00:00"},
            "consensus_unavailable_before_publication",
        ),
        (
            {"peer_calendar__evidence__available_at": "2024-01-08T21:16:00+00:00"},
            "calendar_unavailable",
        ),
        ({"peer_calendar__coverage_from": "2024-01-01T05:00:01+00:00"}, "incomplete_peer_coverage"),
        (
            {"peer_calendar__coverage_through": "2024-01-08T20:59:00+00:00"},
            "incomplete_peer_coverage",
        ),
        (
            {"peer_calendar__coverage_through": "2024-01-08T21:02:00+00:00"},
            "coverage_claims_future_observations",
        ),
        (
            {"peer_calendar__published_reports": ["2024-01-02T13:00:00+00:00"]},
            "peer_already_reported",
        ),
        (
            {"peer_calendar__published_reports": ["2024-01-09T13:00:00+00:00"]},
            "peer_report_outside_coverage",
        ),
        (
            {"peer_calendar__published_reports": ["2023-12-29T13:00:00+00:00"]},
            "peer_report_outside_coverage",
        ),
        (
            {"peer_calendar__published_reports": ["2024-01-02T13:00:00+00:00"] * 2},
            "duplicate_peer_reports",
        ),
        (
            {"peer_calendar__next_report_at": "2024-01-16T21:00:00+00:00"},
            "peer_earnings_before_exit",
        ),
    ],
)
def test_causal_rejections(changes: dict[str, object], reason: str) -> None:
    result = p.assess(observation(**changes))
    assert reason in result.reasons
    assert not result.eligible


@pytest.mark.parametrize(
    "changes",
    [
        {"announcement__published_at": "2024-01-08T13:00:00"},
        {"peer_calendar__published_reports": ["2024-01-08T13:00:00"]},
        {"announcement__estimated_eps": float("nan")},
        {"announcement__reported_eps": float("inf")},
        {"announcement__estimated_eps": "1.0"},
        {"announcement__release__sha256": "bad"},
        {"announcement__release__source": "   "},
        {"origin": "backdated_forward"},
        {"unknown": True},
    ],
)
def test_malformed_inputs_fail_closed(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        observation(**changes)


def test_same_identity_cannot_replace_revised_eps(tmp_path: Path) -> None:
    original = observation()
    path = p.record(tmp_path, original)
    before = path.read_bytes()
    assert p.read_record(path) == original
    revised = observation(announcement__reported_eps=3.0)
    assert p.assess(revised).event_id == p.assess(original).event_id
    with pytest.raises(FileExistsError):
        p.record(tmp_path, revised)
    assert path.read_bytes() == before


def test_rejected_evidence_is_retained(tmp_path: Path) -> None:
    path = p.record(tmp_path, observation(peer_calendar__symbol="MU"))
    receipt = json.loads(path.read_bytes())["payload"]
    assert not receipt["decision_usable"]
    assert receipt["assessment"]["reasons"] == ["unsupported_pair"]
    assert p.read_record(path).peer_calendar.symbol == "MU"


def test_late_forward_capture_is_retained_but_unusable(tmp_path: Path) -> None:
    path = p.record(tmp_path, observation(origin="forward_observation"))
    receipt = json.loads(path.read_bytes())["payload"]
    assert not receipt["decision_usable"]
    assert stamp(receipt["captured_at"]) > stamp("2024-01-08T21:15:00+00:00")
    assert p.read_record(path).origin == "forward_observation"


def test_future_capture_refused(tmp_path: Path) -> None:
    later = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    with pytest.raises(ValueError, match="before its availability"):
        p.record(tmp_path, observation(announcement__release__available_at=later))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "field", ["checksum", "assessment", "filename", "capture", "usability", "version", "duplicate"]
)
def test_journal_corruption_refused(tmp_path: Path, field: str) -> None:
    path = p.record(tmp_path, observation())
    data = json.loads(path.read_bytes())
    if field == "checksum":
        data["sha256"] = "0" * 64
    elif field == "assessment":
        data["payload"]["assessment"]["reasons"] = ["invented"]
    elif field == "filename":
        renamed = tmp_path / ("0" * 64 + ".json")
        path.rename(renamed)
        path = renamed
    elif field == "capture":
        data["payload"]["captured_at"] = "2024-01-01T00:00:00+00:00"
    elif field == "usability":
        data["payload"]["decision_usable"] = False
    elif field == "version":
        data["payload"]["version"] = "another_version"
    if field != "checksum":
        encoded = json.dumps(data["payload"], sort_keys=True, separators=(",", ":")).encode()
        data["sha256"] = hashlib.sha256(encoded).hexdigest()
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    if field == "duplicate":
        raw = raw.replace(b'{"payload":', b'{"sha256":"fake","payload":', 1)
    path.write_bytes(raw)
    with pytest.raises(ValueError, match=r"journal|capture|assessment|version"):
        p.read_record(path)


@pytest.mark.parametrize("delta", [timedelta(0), timedelta(microseconds=1)])
def test_forward_capture_exact_decision_boundary(tmp_path, monkeypatch, delta):
    obs = observation(origin="forward_observation")
    monkeypatch.setattr(p, "_utc_now", lambda: obs.decision_at + delta)
    receipt = p.record(tmp_path, obs)
    assert p.read_receipt(receipt)[1] == (delta == timedelta(0))


@pytest.mark.parametrize(
    ("moment", "usable"),
    [
        (p.HISTORICAL_IMPORT_START - timedelta(microseconds=1), False),
        (p.HISTORICAL_IMPORT_START, True),
        (p.HISTORICAL_IMPORT_BEFORE - timedelta(microseconds=1), True),
        (p.HISTORICAL_IMPORT_BEFORE, False),
    ],
)
def test_historical_origin_fixed_window_boundaries(moment, usable):
    obs = observation().model_copy(update={"decision_at": moment})
    assert p._origin_usable(obs, moment + timedelta(days=100)) == usable
