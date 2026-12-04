"""One daily immutable Finnhub calendar snapshot; no returns, AV calls or orders."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from semiedge.config.settings import AppSettings
from semiedge.data.earnings_sources import HttpGet, urllib_get
from semiedge.research.peer_earnings import GROUPS

URL = "https://finnhub.io/api/v1/calendar/earnings"
MAX_BYTES = 8 * 1024 * 1024
SYMBOLS = frozenset(s for group in GROUPS for s in group)


def _write(path: Path, payload: object) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, sort_keys=True, allow_nan=False)
        stream.write("\n")


def _pairs(items: list[tuple[str, object]]) -> dict[str, object]:
    keys = [k for k, _ in items]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate JSON field")
    return dict(items)


def capture(out: Path, api_key: str, *, http_get: HttpGet = urllib_get) -> dict[str, object]:
    """Actual-clock capture. A failed attempt is retained; repeated date refuses before HTTP."""
    if not api_key.strip():
        raise ValueError("Finnhub credential is missing")
    started = datetime.now(UTC)
    day = started.astimezone(ZoneInfo("America/New_York")).date()
    last = day + timedelta(days=45)
    directory = out / day.isoformat()
    directory.mkdir(parents=True, exist_ok=False)
    metadata: dict[str, object] = {
        "source": "finnhub",
        "capture_started_at": started.isoformat(),
        "from": day.isoformat(),
        "to": last.isoformat(),
        "symbols": sorted(SYMBOLS),
        "status": "attempted",
    }
    _write(directory / "attempt.json", metadata)
    url = URL + "?" + urlencode({"from": day.isoformat(), "to": last.isoformat()})
    try:
        status, body = http_get(url, {"X-Finnhub-Token": api_key}, 20.0)
    except Exception:
        metadata.update(status="failed", reason="transport_error")
        _write(directory / "result.json", metadata)
        return metadata
    metadata["received_at"] = datetime.now(UTC).isoformat()
    reason, rows = _validate(status, body, api_key)
    if reason is not None:
        metadata.update(status="failed", reason=reason)
    else:
        with (directory / "response.json").open("xb") as stream:
            stream.write(body)
        metadata.update(
            status="captured",
            sha256=hashlib.sha256(body).hexdigest(),
            rows=len(rows),
            u16_rows=sum(
                isinstance(r, dict)
                and isinstance(r.get("symbol"), str)
                and r.get("symbol") in SYMBOLS
                for r in rows
            ),
            note="source snapshot only; publication clock/EPS basis/coverage not verified",
        )
    _write(directory / "result.json", metadata)
    return metadata


def _validate(status: int, body: bytes, api_key: str) -> tuple[str | None, list[object]]:
    checks = (
        (status != 200, "http_error"),
        (len(body) > MAX_BYTES, "oversized_response"),
        (api_key.encode() in body, "credential_echo"),
    )
    reason = next((reason for failed, reason in checks if failed), None)
    if reason is not None:
        return reason, []
    try:
        raw = json.loads(body, object_pairs_hook=_pairs)
        json.dumps(raw, allow_nan=False)
    except (ValueError, UnicodeError, RecursionError):
        return "malformed_json", []
    pending = [raw]
    while pending:
        item = pending.pop()
        if isinstance(item, str) and api_key in item:
            return "credential_echo", []
        if isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    if not isinstance(raw, dict) or not isinstance(raw.get("earningsCalendar"), list):
        return "missing_calendar", []
    if any(k in raw for k in ("error", "Error", "Information", "Note")):
        return "vendor_error", []
    return None, raw["earningsCalendar"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    secret = AppSettings().finnhub_api_key
    if secret is None:
        raise SystemExit("Finnhub credential is missing")
    result = capture(args.out, secret.get_secret_value())
    sys.stdout.write(json.dumps(result, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
