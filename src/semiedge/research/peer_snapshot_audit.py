"""Offline, price-free evidence gaps in an existing approved Finnhub capture."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from semiedge.research.peer_earnings import GROUPS, HISTORICAL_IMPORT_BEFORE, EvidenceModel

SYMBOLS = frozenset(s for group in GROUPS for s in group)
GAPS = (
    "missing_issuer_release_and_exact_publication_proof",
    "missing_eps_basis_currency_unit_match",
    "missing_prepublication_consensus_archive_proof",
    "missing_complete_asof_peer_calendar_archive",
    "missing_independent_availability_and_rights_review",
)


class Capture(EvidenceModel):
    source: Literal["finnhub"]
    capture_started_at: datetime
    first: date = Field(alias="from")
    last: date = Field(alias="to")
    symbols: tuple[str, ...]


class Attempt(Capture):
    status: Literal["attempted"]


class Receipt(Capture):
    status: Literal["captured"]
    received_at: datetime
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    rows: int = Field(ge=0)
    u16_rows: int = Field(ge=0)
    note: str


class SnapshotAuditError(ValueError):
    """Only fixed local audit codes may escape into a public gap report."""


def _read(path: Path, maximum: int) -> bytes:
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if len(raw) > maximum:
        raise SnapshotAuditError("snapshot_file_oversized")
    return raw


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json(raw: bytes) -> Any:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        if len({key for key, _ in items}) != len(items):
            raise SnapshotAuditError("duplicate_snapshot_json_key")
        return dict(items)

    value = json.loads(raw, object_pairs_hook=pairs)
    json.dumps(value, allow_nan=False)
    return value


def audit_snapshot(directory: Path) -> dict[str, Any]:
    """Validate only local bytes/schema/clock consistency, never authorize an event."""
    try:
        return _audit(directory)
    except SnapshotAuditError as exc:
        reason = str(exc)
    except OSError:
        reason = "snapshot_file_unavailable"
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        reason = "invalid_snapshot_schema_or_json"
    return {
        "schema": "peer_snapshot_audit_v1",
        "integrity_verified": False,
        "historical_ready": False,
        "verified_event_ready": False,
        "blockers": [reason],
    }


def _audit(directory: Path) -> dict[str, Any]:
    attempt_bytes = _read(directory / "attempt.json", 64 * 1024)
    receipt_bytes = _read(directory / "result.json", 64 * 1024)
    _json(attempt_bytes)
    receipt_json = _json(receipt_bytes)
    if isinstance(receipt_json, dict) and receipt_json.get("status") != "captured":
        raise SnapshotAuditError("capture_not_completed")
    attempt = Attempt.model_validate_json(attempt_bytes)
    receipt = Receipt.model_validate_json(receipt_bytes)
    _check_metadata(attempt, receipt)
    raw = _read(directory / "response.json", 8 * 1024 * 1024)
    if _sha(raw) != receipt.sha256:
        raise SnapshotAuditError("response_hash_mismatch")
    body = _json(raw)
    if not isinstance(body, dict) or not isinstance(body.get("earningsCalendar"), list):
        raise SnapshotAuditError("missing_calendar_schema")
    if any(key in body for key in ("error", "Error", "Information", "Note")):
        raise SnapshotAuditError("vendor_error_payload")
    rows = body["earningsCalendar"]
    selected = [
        row
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("symbol"), str) and row["symbol"] in SYMBOLS
    ]
    if receipt.rows != len(rows) or receipt.u16_rows != len(selected):
        raise SnapshotAuditError("capture_row_count_mismatch")
    observations = [_observation(row, receipt) for row in selected]
    conflicts = _conflicts(selected)
    malformed = sum(
        not isinstance(row, dict) or not isinstance(row.get("symbol"), str) for row in rows
    )
    blockers = list(GAPS)
    if receipt.received_at >= HISTORICAL_IMPORT_BEFORE:
        blockers.append("capture_after_frozen_historical_end")
    if conflicts:
        blockers.append("duplicate_or_conflicting_schedule_rows")
    if malformed:
        blockers.append("malformed_calendar_rows")
    return {
        "schema": "peer_snapshot_audit_v1",
        "integrity_verified": True,
        "historical_ready": False,
        "verified_event_ready": False,
        "input_sha256": {
            "attempt.json": _sha(attempt_bytes),
            "result.json": _sha(receipt_bytes),
            "response.json": _sha(raw),
        },
        "capture_started_at": receipt.capture_started_at.isoformat(),
        "received_at": receipt.received_at.isoformat(),
        "counts": {
            "raw_rows": len(rows),
            "u16_schedule_rows": len(selected),
            "observed_estimates": sum(o["estimate_observed"] for o in observations),
            "malformed_rows": malformed,
        },
        "schedule_conflicts": conflicts,
        "observations": observations,
        "blockers": blockers,
        "note": "local integrity assertions only; no event, label or canonical Review produced",
    }


def _check_metadata(attempt: Attempt, receipt: Receipt) -> None:
    fields = ("source", "capture_started_at", "first", "last", "symbols")
    if any(getattr(attempt, k) != getattr(receipt, k) for k in fields):
        raise SnapshotAuditError("attempt_receipt_metadata_mismatch")
    if receipt.symbols != tuple(sorted(SYMBOLS)):
        raise SnapshotAuditError("capture_symbol_inventory_mismatch")
    day = receipt.capture_started_at.astimezone(ZoneInfo("America/New_York")).date()
    if (
        receipt.received_at < receipt.capture_started_at
        or receipt.first != day
        or receipt.last != day + timedelta(days=45)
    ):
        raise SnapshotAuditError("capture_clock_or_request_range_mismatch")


def _number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _observation(row: dict[str, Any], receipt: Receipt) -> dict[str, Any]:
    gaps = list(GAPS)
    try:
        scheduled = date.fromisoformat(row["date"])
    except (ValueError, TypeError, KeyError):
        scheduled = None
        gaps.append("missing_or_invalid_scheduled_date")
    if scheduled is not None and not receipt.first <= scheduled <= receipt.last:
        gaps.append("schedule_outside_requested_range")
    category = row.get("hour")
    if category not in ("amc", "bmo", "dmh"):
        category = None
        gaps.append("missing_or_invalid_session_category")
    year, quarter = row.get("year"), row.get("quarter")
    if type(year) is not int or not 1900 <= year <= 2200:
        year = None
        gaps.append("missing_or_invalid_vendor_year")
    if type(quarter) is not int or not 1 <= quarter <= 4:
        quarter = None
        gaps.append("missing_or_invalid_vendor_quarter")
    estimate, actual = _number(row.get("epsEstimate")), _number(row.get("epsActual"))
    if not estimate:
        gaps.append("missing_finite_estimate")
    if not actual:
        gaps.append("missing_finite_reported_eps")
    return {
        "symbol": row["symbol"],
        "scheduled_date": scheduled.isoformat() if scheduled else None,
        "session_category": category,
        "vendor_year": year,
        "vendor_quarter": quarter,
        "estimate_observed": estimate,
        "reported_eps_observed": actual,
        "estimate_local_receipt_at": receipt.received_at.isoformat() if estimate else None,
        "publication_at": None,
        "prepublication_consensus_verified": False,
        "verified_event_ready": False,
        "blockers": gaps,
    }


def _conflicts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[tuple[str, int, int], list[str]] = {}
    for row in rows:
        year, quarter = row.get("year"), row.get("quarter")
        if type(year) is int and type(quarter) is int:
            key = row["symbol"], year, quarter
            seen.setdefault(key, []).append(_sha(json.dumps(row, sort_keys=True).encode()))
    return [
        {
            "symbol": key[0],
            "vendor_year": key[1],
            "vendor_quarter": key[2],
            "kind": "duplicate" if len(set(values)) == 1 else "conflict",
            "rows": len(values),
        }
        for key, values in sorted(seen.items())
        if len(values) > 1
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("audit output exists; refusing to overwrite")
    report = audit_snapshot(args.snapshot)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, sort_keys=True, allow_nan=False, indent=2)
        stream.write("\n")
    sys.stdout.write(
        json.dumps(
            {
                k: report[k]
                for k in (
                    "integrity_verified",
                    "historical_ready",
                    "verified_event_ready",
                    "blockers",
                )
            },
            sort_keys=True,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
