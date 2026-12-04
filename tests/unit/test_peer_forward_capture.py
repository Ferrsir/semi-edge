"""Synthetic transport, quota, immutable bytes and credential-containment checks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from semiedge.research import peer_forward_capture as c

TOKEN = "SYNTHETIC-ONLY-TOKEN"


def test_capture_pins_bytes_clocks_and_refuses_second_attempt(tmp_path: Path) -> None:
    payload = b'{"earningsCalendar":[{"symbol":"NVDA","date":"2099-01-01"}]}'
    calls = []

    def get(url: str, headers: object, timeout: float) -> tuple[int, bytes]:
        calls.append((url, headers, timeout))
        return 200, payload

    result = c.capture(tmp_path, TOKEN, http_get=get)
    assert result["status"] == "captured"
    assert result["u16_rows"] == 1
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    raw = next(tmp_path.glob("*/response.json"))
    assert raw.read_bytes() == payload
    assert TOKEN not in json.dumps(result)
    assert calls[0][0].startswith(c.URL + "?")
    assert TOKEN not in calls[0][0]
    with pytest.raises(FileExistsError):
        c.capture(tmp_path, TOKEN, http_get=get)
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("status", "body", "reason"),
    [
        (429, b"rate limit", "http_error"),
        (200, b'{"earningsCalendar":[],"echo":"SYNTHETIC-ONLY-TOKEN"}', "credential_echo"),
        (200, b'{"earningsCalendar":[],"earningsCalendar":[]}', "malformed_json"),
        (200, b'{"earningsCalendar":NaN}', "malformed_json"),
        (200, b'{"error":"unavailable"}', "missing_calendar"),
        (200, b'{"earningsCalendar":[],"error":"unavailable"}', "vendor_error"),
        (200, b"x" * (c.MAX_BYTES + 1), "oversized_response"),
    ],
)
def test_failure_is_sanitized_retained_and_not_retried(
    tmp_path: Path,
    status: int,
    body: bytes,
    reason: str,
) -> None:
    result = c.capture(tmp_path, TOKEN, http_get=lambda *_: (status, body))
    assert result["status"] == "failed"
    assert result["reason"] == reason
    assert not list(tmp_path.glob("*/response.json"))
    assert TOKEN not in next(tmp_path.glob("*/result.json")).read_text()
    with pytest.raises(FileExistsError):
        c.capture(tmp_path, TOKEN, http_get=lambda *_: pytest.fail("retry"))


def test_exception_text_cannot_escape(tmp_path: Path) -> None:
    def get(*_: object) -> tuple[int, bytes]:
        raise RuntimeError(TOKEN)

    result = c.capture(tmp_path, TOKEN, http_get=get)
    assert result["reason"] == "transport_error"
    assert TOKEN not in json.dumps(result)
    assert TOKEN not in next(tmp_path.glob("*/result.json")).read_text()


def test_missing_key_refuses_before_writing_or_network(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="missing"):
        c.capture(tmp_path, " ", http_get=lambda *_: pytest.fail("network"))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"[" * 20000, "malformed_json"),
        (b'{"earningsCalendar":[],"note":"\\u0053YNTHETIC_SECRET"}', "credential_echo"),
    ],
)
def test_nested_or_escaped_secret_response_is_not_saved(body, reason):
    from semiedge.research.peer_forward_capture import _validate

    assert _validate(200, body, "SYNTHETIC_SECRET") == (reason, [])
