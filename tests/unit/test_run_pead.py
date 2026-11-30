"""pead_v1 runner input checks, on temporary files only (no market data, no network)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from semiedge.research import earnings_history as eh
from semiedge.research import run_pead as rp

SYM = rp.h6.U60H[0]


def _store(tmp: Path, body: bytes) -> Path:
    store = tmp / "earnings"
    store.mkdir()
    (store / f"{SYM}.json").write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    (store / eh.MANIFEST).write_text(json.dumps({SYM: {"sha256": digest, "fetched_at": "x"}}))
    return store


def _report(tmp: Path, digest: str, may_run: str, monkeypatch: pytest.MonkeyPatch) -> None:
    report = tmp / "report.md"
    report.write_text(
        f"| {SYM} | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | t | `{digest}` |\n\n"
        f"Test may run: {may_run} (acquisition ended and at most 6 unavailable).\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(rp.eh, "REPORT", report)
    monkeypatch.setattr(rp, "committed", lambda path: None)


BODY = json.dumps({"symbol": SYM, "quarterlyEarnings": [
    {"fiscalDateEnding": "2024-03-31", "reportedDate": "2024-05-01", "reportTime": "post-market",
     "reportedEPS": "1.2", "estimatedEPS": "1.0"}]}).encode()  # fmt: skip


def test_events_load_when_every_hash_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path, BODY)
    _report(tmp_path, hashlib.sha256(BODY).hexdigest(), "yes", monkeypatch)
    events, counts = rp.load_events(store)
    assert [(e.symbol, str(e.a)) for e in events] == [(SYM, "2024-05-02")]
    assert counts["events"] == 1
    assert counts["symbols_with_earnings"] == 1


def test_the_report_must_allow_the_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(tmp_path, BODY)
    _report(tmp_path, hashlib.sha256(BODY).hexdigest(), "no", monkeypatch)
    with pytest.raises(rp.PeadFailedError, match="does not allow"):
        rp.load_events(store)


def test_a_changed_response_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = _store(tmp_path, BODY)
    _report(tmp_path, "0" * 64, "yes", monkeypatch)
    with pytest.raises(rp.PeadFailedError, match="differ from the validated"):
        rp.load_events(store)
    # the manifest disagreeing with the report is refused too
    _report(tmp_path, hashlib.sha256(BODY).hexdigest(), "yes", monkeypatch)
    (store / eh.MANIFEST).write_text(json.dumps({SYM: {"sha256": "1" * 64, "fetched_at": "x"}}))
    with pytest.raises(rp.PeadFailedError):
        rp.load_events(store)


def test_engine_paths_exist() -> None:
    for p in rp.ENGINE_PATHS:
        assert (rp.ROOT / p).exists(), p
