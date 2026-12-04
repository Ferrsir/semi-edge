"""Synthetic approved-transport snapshots only; never vendor observations or prices."""

import hashlib
import json
from datetime import UTC, datetime

import pytest

from semiedge.research import peer_forward_capture as capture
from semiedge.research import peer_snapshot_audit as audit


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 4, 13, tzinfo=UTC)

    monkeypatch.setattr(capture, "datetime", FixedClock)
    raw = json.dumps(
        {
            "earningsCalendar": [
                {
                    "symbol": "NVDA",
                    "date": "2026-12-10",
                    "year": 2026,
                    "quarter": 4,
                    "hour": "amc",
                    "epsEstimate": 1.5,
                    "epsActual": None,
                }
            ]
        }
    ).encode()
    out = tmp_path / "synthetic-capture"
    result = capture.capture(out, "SYNTHETIC-ONLY", http_get=lambda *_: (200, raw))
    return out / result["from"]


def rewrite(directory, body):
    raw = json.dumps(body).encode()
    (directory / "response.json").write_bytes(raw)
    receipt = json.loads((directory / "result.json").read_bytes())
    receipt["sha256"] = hashlib.sha256(raw).hexdigest()
    rows = body.get("earningsCalendar", []) if isinstance(body, dict) else []
    receipt["rows"] = len(rows)
    receipt["u16_rows"] = sum(
        isinstance(r, dict) and isinstance(r.get("symbol"), str) and r["symbol"] in audit.SYMBOLS
        for r in rows
    )
    (directory / "result.json").write_text(json.dumps(receipt), encoding="utf-8")


def test_verified_bytes_are_observations_and_never_earnings_signals(snapshot):
    result = audit.audit_snapshot(snapshot)
    assert result["integrity_verified"]
    assert not result["historical_ready"]
    assert not result["verified_event_ready"]
    assert result["counts"]["observed_estimates"] == 1
    (observation,) = result["observations"]
    assert observation["estimate_local_receipt_at"] == "2026-12-04T13:00:00+00:00"
    assert observation["publication_at"] is None
    assert observation["session_category"] == "amc"
    assert "missing_issuer_release_and_exact_publication_proof" in observation["blockers"]


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("raw", "response_hash_mismatch"),
        ("rows", "capture_row_count_mismatch"),
        ("clock", "capture_clock_or_request_range_mismatch"),
        ("metadata", "attempt_receipt_metadata_mismatch"),
        ("source", "invalid_snapshot_schema_or_json"),
        ("failed", "capture_not_completed"),
        ("missing", "snapshot_file_unavailable"),
    ],
)
def test_tampered_missing_or_failed_snapshot_blocks_with_fixed_codes(snapshot, fault, reason):
    path = snapshot / "result.json"
    data = json.loads(path.read_bytes())
    if fault == "raw":
        with (snapshot / "response.json").open("ab") as stream:
            stream.write(b" ")
    elif fault == "missing":
        (snapshot / "response.json").unlink()
    else:
        if fault == "rows":
            data["rows"] += 1
        elif fault == "clock":
            data["received_at"] = "2026-12-04T12:59:00+00:00"
        elif fault == "metadata":
            data["from"] = "2026-12-05"
        elif fault == "source":
            data["source"] = "unapproved-source"
        elif fault == "failed":
            data["status"] = "failed"
        path.write_text(json.dumps(data), encoding="utf-8")
    result = audit.audit_snapshot(snapshot)
    assert not result["integrity_verified"]
    assert result["blockers"] == [reason]


def test_duplicate_or_conflicting_vendor_period_is_retained_and_blocked(snapshot):
    body = json.loads((snapshot / "response.json").read_bytes())
    body["earningsCalendar"].append({**body["earningsCalendar"][0], "epsEstimate": 2.0})
    rewrite(snapshot, body)
    result = audit.audit_snapshot(snapshot)
    assert result["integrity_verified"]
    assert result["schedule_conflicts"][0]["kind"] == "conflict"
    assert len(result["observations"]) == 2
    assert not result["verified_event_ready"]


@pytest.mark.parametrize("value", [True, "1.5", None])
def test_non_numeric_missing_or_boolean_estimate_is_not_an_observed_number(snapshot, value):
    body = json.loads((snapshot / "response.json").read_bytes())
    body["earningsCalendar"][0]["epsEstimate"] = value
    rewrite(snapshot, body)
    (observation,) = audit.audit_snapshot(snapshot)["observations"]
    assert not observation["estimate_observed"]
    assert observation["estimate_local_receipt_at"] is None
    assert "missing_finite_estimate" in observation["blockers"]


def test_empty_capture_and_injected_extra_assertions_never_promote(snapshot):
    body = json.loads((snapshot / "response.json").read_bytes())
    body["earningsCalendar"][0].update(
        historical_ready=True,
        verified_event_ready=True,
        publication_at="2026-12-10T21:10:00Z",
        epsBasis="GAAP",
    )
    rewrite(snapshot, body)
    assert not audit.audit_snapshot(snapshot)["verified_event_ready"]
    rewrite(snapshot, {"earningsCalendar": []})
    result = audit.audit_snapshot(snapshot)
    assert result["counts"]["raw_rows"] == 0
    assert not result["historical_ready"]


@pytest.mark.parametrize(
    "raw",
    [
        b'{"earningsCalendar":[],"earningsCalendar":[]}',
        b'{"earningsCalendar":[],"x":NaN}',
        b"[" * 20000,
    ],
)
def test_duplicate_nonfinite_or_recursive_json_is_rejected_even_if_hash_matches(snapshot, raw):
    (snapshot / "response.json").write_bytes(raw)
    receipt = json.loads((snapshot / "result.json").read_bytes())
    receipt["sha256"] = hashlib.sha256(raw).hexdigest()
    (snapshot / "result.json").write_text(json.dumps(receipt), encoding="utf-8")
    assert not audit.audit_snapshot(snapshot)["integrity_verified"]


def test_cli_exclusive_output_preserves_original_report(snapshot, tmp_path, monkeypatch, capsys):
    output = tmp_path / "audit.json"
    monkeypatch.setattr(
        audit.sys,
        "argv",
        ["peer_snapshot_audit", "--snapshot", str(snapshot), "--output", str(output)],
    )
    audit.main()
    assert not json.loads(capsys.readouterr().out)["historical_ready"]
    original = output.read_bytes()
    with pytest.raises(SystemExit, match="exists"):
        audit.main()
    assert output.read_bytes() == original
