"""pead_v1 runner input checks, on temporary files only (no market data, no network)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from semiedge.research import earnings_history as eh
from semiedge.research import run_pead as rp

U60H = rp.h6.U60H
SYM = U60H[0]
BODY = json.dumps({"symbol": SYM, "quarterlyEarnings": [
    {"fiscalDateEnding": "2024-03-31", "reportedDate": "2024-05-01", "reportTime": "post-market",
     "reportedEPS": "1.2", "estimatedEPS": "1.0"}]}).encode()  # fmt: skip


def _empty(sym: str) -> bytes:
    return json.dumps({"symbol": sym, "quarterlyEarnings": []}).encode()


def _setup(
    tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    unavailable: tuple[str, ...] = (),
    may_run: str = "yes",
    drop_from_report: tuple[str, ...] = (),
    extra_manifest: tuple[str, ...] = (),
    duplicate: str | None = None,
) -> Path:
    """A store and committed-report stand-in covering U60H, with optional defects."""
    store = tmp / "earnings"
    store.mkdir()
    manifest, lines = {}, []
    for sym in U60H:
        if sym in unavailable:
            continue
        body = BODY if sym == SYM else _empty(sym)
        (store / f"{sym}.json").write_bytes(body)
        digest = hashlib.sha256(body).hexdigest()
        manifest[sym] = {"sha256": digest, "fetched_at": "x"}
        if sym not in drop_from_report:
            lines.append(f"| {sym} | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | t | `{digest}` |")
    for sym in extra_manifest:
        manifest[sym] = {"sha256": "2" * 64, "fetched_at": "x"}
    if duplicate:
        lines.append(lines[0])
    (store / eh.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
    listed = ", ".join(unavailable) or "none"
    report = tmp / "report.md"
    report.write_text(
        "\n".join(lines) + f"\n\nSource-unavailable symbols ({len(unavailable)}): {listed}\n"
        f"Test may run: {may_run} (acquisition ended and at most 6 unavailable).\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(rp.eh, "REPORT", report)
    monkeypatch.setattr(rp, "committed", lambda path: None)
    return store


def test_events_load_when_every_hash_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _setup(tmp_path, monkeypatch, unavailable=U60H[-2:])
    events, counts = rp.load_events(store)
    assert [(e.symbol, str(e.a)) for e in events] == [(SYM, "2024-05-02")]
    assert counts["events"] == 1
    assert counts["symbols_accepted"] == 58
    assert counts["source_unavailable"] == list(U60H[-2:])
    assert len(counts["symbols_with_empty_history"]) == 57
    assert SYM not in counts["symbols_with_no_test_events"]


def test_the_report_must_allow_the_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = _setup(tmp_path, monkeypatch, may_run="no")
    with pytest.raises(rp.PeadFailedError, match="does not allow"):
        rp.load_events(store)


@pytest.mark.parametrize(
    "defect",
    [
        {"unavailable": U60H[-7:]},  # 7 unavailable > 6
        {"drop_from_report": (U60H[3],)},  # a symbol neither hashed nor unavailable
        {"duplicate": "yes"},  # a symbol listed twice
    ],
)
def test_report_coverage_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, defect: dict[str, object]
) -> None:
    store = _setup(tmp_path, monkeypatch, **defect)  # type: ignore[arg-type]
    with pytest.raises(rp.PeadFailedError, match="coverage"):
        rp.load_events(store)


def test_manifest_and_report_must_name_the_same_symbols(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _setup(tmp_path, monkeypatch, unavailable=(U60H[-1],), extra_manifest=(U60H[-1],))
    with pytest.raises(rp.PeadFailedError, match="different symbols"):
        rp.load_events(store)


def test_a_changed_response_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = _setup(tmp_path, monkeypatch)
    (store / f"{SYM}.json").write_bytes(_empty(SYM))
    with pytest.raises(rp.PeadFailedError, match="differ from the validated"):
        rp.load_events(store)


def test_engine_paths_exist() -> None:
    for p in rp.ENGINE_PATHS:
        assert (rp.ROOT / p).exists(), p


def test_preflight_uses_input_checks_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from subprocess import CompletedProcess

    def git(*args: str) -> CompletedProcess[str]:
        return CompletedProcess(args, 0, "test-head\n" if args[0] == "rev-parse" else "", "")

    store = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(rp, "_git", git)

    def check_inputs(path: Path) -> None:
        assert path == tmp_path

    def forbidden_load(*args: object, **kwargs: object) -> None:
        pytest.fail("preflight must not decode price bars")

    monkeypatch.setattr(rp, "check_inputs", check_inputs)
    monkeypatch.setattr(rp, "load", forbidden_load)
    monkeypatch.setattr(rp.sys, "argv", [
        "run_pead", "preflight", "--data-dir", str(tmp_path), "--earnings", str(store),
    ])  # fmt: skip
    rp.main()


def test_preflight_refuses_an_uncommitted_spec(monkeypatch: pytest.MonkeyPatch) -> None:
    def reject(path: Path) -> None:
        assert path == rp.SPEC
        raise rp.H5FailedError("spec has uncommitted changes")

    monkeypatch.setattr(rp, "committed", reject)
    with pytest.raises(rp.H5FailedError, match="spec has uncommitted changes"):
        rp.verify_inputs(Path("unused"), Path("unused"), {})


@pytest.mark.parametrize("failing_command", ["status", "rev-parse"])
def test_preflight_refuses_git_failure(
    monkeypatch: pytest.MonkeyPatch, failing_command: str
) -> None:
    from subprocess import CompletedProcess

    def git(*args: str) -> CompletedProcess[str]:
        return CompletedProcess(args, int(args[0] == failing_command), "", "")

    monkeypatch.setattr(rp, "_git", git)
    with pytest.raises(rp.PeadFailedError, match="could not verify"):
        rp.verify_inputs(Path("unused"), Path("unused"), {})
