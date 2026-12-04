"""Temporary synthetic bundles only; no genuine review/market evidence is manufactured."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from test_peer_earnings_engine import DAY, SESSIONS, candidate

from semiedge.research import peer_earnings as evidence
from semiedge.research import run_peer_earnings as runner


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")


def ref(path: Path, root: Path) -> dict[str, str]:
    return {
        "path": path.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


@pytest.fixture
def bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
    repo, inputs = tmp_path / "synthetic-repo", tmp_path / "inputs"
    inputs.mkdir()
    # Stub repository tracking only. Every input and execution below is synthetic.
    monkeypatch.setattr(runner, "_committed", lambda *_: True)
    monkeypatch.setattr(runner, "_runtime_blockers", lambda *_: [])
    for name in runner.ENGINE_FILES:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("SYNTHETIC engine digest fixture", encoding="utf-8")
    source_refs = []
    for i in range(3):
        path = inputs / f"source-{i}.json"
        write_json(path, {"synthetic": True, "kind": i})
        source_refs.append(ref(path, inputs))
    obs = candidate().observation
    announcement = obs.announcement.model_copy(
        update={
            "release": obs.announcement.release.model_copy(
                update={"sha256": source_refs[0]["sha256"]}
            ),
            "consensus": obs.announcement.consensus.model_copy(
                update={"sha256": source_refs[1]["sha256"]}
            ),
        }
    )
    calendar = obs.peer_calendar.model_copy(
        update={
            "evidence": obs.peer_calendar.evidence.model_copy(
                update={"sha256": source_refs[2]["sha256"]}
            ),
        }
    )
    obs = obs.model_copy(update={"announcement": announcement, "peer_calendar": calendar})
    receipt = evidence.record(inputs / "receipts", obs)
    bars = {}
    for symbol in runner.SYMBOLS:
        frame = pd.DataFrame(
            {
                "session": pd.to_datetime(SESSIONS),
                "symbol": symbol,
                "source": "alpaca",
                "feed": "sip",
                "adjustment": "split",
                "open": 100.0,
                "close": 100.0,
                "high": 110.0,
                "low": 90.0,
                "volume": 1e6,
                "fetched_at": pd.Timestamp("2026-12-01", tz="UTC"),
            }
        )
        if symbol == "NVDA":
            frame.loc[frame["session"].eq(pd.Timestamp(DAY)), "close"] = 105.0
        path = inputs / f"{symbol}.parquet"
        frame.to_parquet(path)
        bars[symbol] = ref(path, inputs)
    manifest_path = repo / "docs/manifest.json"
    digest, errors = runner.engine_digest(repo)
    assert not errors
    manifest = {
        "version": "peer_earnings_v1",
        "engine_sha256": digest,
        "receipts": [ref(receipt, inputs)],
        "sources": source_refs,
        "bars": bars,
        "realized_reports": {},
        "review_path": "docs/review.json",
    }
    write_json(manifest_path, manifest)
    review = {
        "verdict": "PASS",
        "provider": "claude",
        "engine_sha256": digest,
        "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
        "review_url": "https://github.com/Ferrsir/semi-edge/pull/0#synthetic-only",
        "historical_availability_evidence": "SYNTHETIC ONLY: no historical availability claim.",
        "source_rights_evidence": "SYNTHETIC TEST FIXTURE ONLY: no vendor data or rights involved.",
    }
    write_json(repo / "docs/review.json", review)
    return repo, inputs, manifest_path


def test_readiness_never_parses_bar_prices(
    bundle: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, inputs, manifest = bundle

    def forbidden(*_: object, **__: object) -> None:
        pytest.fail("readiness opened the price parser")

    monkeypatch.setattr(runner.pd, "read_parquet", forbidden)
    assert runner.readiness(manifest, inputs, repo)["ready"]


def test_synthetic_bundle_runs_once_with_costs_and_provenance(
    bundle: tuple[Path, Path, Path],
    tmp_path: Path,
) -> None:
    repo, inputs, manifest = bundle
    output = tmp_path / "result"
    result = runner.run(manifest, inputs, output, repo)
    assert result["verdict"] == "INCONCLUSIVE"
    assert result["mean_r"] == pytest.approx(-0.002)
    assert result["stress_mean_r"] == pytest.approx(-0.004)
    assert set(result["bar_validation"]) == runner.SYMBOLS
    assert (output / "events.json").exists()
    before = (output / "result.json").read_bytes()
    with pytest.raises(FileExistsError):
        runner.run(manifest, inputs, output, repo)
    assert (output / "result.json").read_bytes() == before


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("bar", "input_hash_mismatch"),
        ("receipt", "input_hash_mismatch"),
        ("source", "input_hash_mismatch"),
        ("review", "missing_or_invalid_independent_review"),
        ("engine", "manifest_engine_digest_mismatch"),
        ("manifest", "missing_or_invalid_manifest"),
    ],
)
def test_corrupt_bundle_blocks_before_price_parse_or_output(
    bundle: tuple[Path, Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
    reason: str,
) -> None:
    repo, inputs, manifest = bundle
    data = json.loads(manifest.read_bytes())
    paths = {
        "bar": inputs / data["bars"]["SPY"]["path"],
        "receipt": inputs / data["receipts"][0]["path"],
        "source": inputs / data["sources"][0]["path"],
        "review": repo / data["review_path"],
        "engine": repo / runner.ENGINE_FILES[0],
        "manifest": manifest,
    }
    paths[fault].write_bytes(b"CORRUPTED SYNTHETIC FIXTURE")
    monkeypatch.setattr(runner.pd, "read_parquet", lambda *_a, **_k: pytest.fail("read a price"))
    output = tmp_path / "should-not-exist"
    status = runner.readiness(manifest, inputs, repo)
    assert not status["ready"]
    assert any(reason in s for s in status["blockers"])
    with pytest.raises(ValueError, match="blocked"):
        runner.run(manifest, inputs, output, repo)
    assert not output.exists()


def test_uncommitted_bundle_and_wrong_review_digest_refused(
    bundle: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, inputs, manifest = bundle
    monkeypatch.setattr(runner, "_committed", lambda *_: False)
    blockers = runner.readiness(manifest, inputs, repo)["blockers"]
    assert "manifest_not_committed" in blockers
    assert "review_not_committed" in blockers
    assert any("uncommitted_engine_file" in b for b in blockers)


@pytest.mark.parametrize(
    "fault", ["coverage", "escape", "raw_evidence", "duplicate", "wrong_review"]
)
def test_manifest_schema_coverage_and_source_proof_gate(
    bundle: tuple[Path, Path, Path],
    fault: str,
) -> None:
    repo, inputs, manifest = bundle
    data = json.loads(manifest.read_bytes())
    if fault == "coverage":
        del data["bars"]["MU"]
    elif fault == "escape":
        data["sources"][0]["path"] = "../outside-source.json"
    elif fault == "raw_evidence":
        data["sources"] = data["sources"][:1]
    elif fault == "duplicate":
        data["receipts"] *= 2
    if fault == "wrong_review":
        review_path = repo / data["review_path"]
        review = json.loads(review_path.read_bytes())
        review["engine_sha256"] = "0" * 64
        write_json(review_path, review)
    write_json(manifest, data)
    if fault != "wrong_review":
        review_path = repo / data["review_path"]
        review = json.loads(review_path.read_bytes())
        review["manifest_sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
        write_json(review_path, review)
    result = runner.readiness(manifest, inputs, repo)
    assert not result["ready"]
    expected = {
        "coverage": "bar_symbol_coverage_must_be_exact_U16_SPY_SMH",
        "escape": "missing_or_unsafe_input:../outside-source.json",
        "raw_evidence": "missing_raw_source_evidence:",
        "duplicate": "duplicate_event_identity",
        "wrong_review": "review_does_not_cover_exact_engine_and_inputs",
    }[fault]
    assert any(expected in reason for reason in result["blockers"])
    if fault != "wrong_review":
        assert "review_does_not_cover_exact_engine_and_inputs" not in result["blockers"]


def test_duplicate_json_manifest_refused(bundle: tuple[Path, Path, Path]) -> None:
    repo, inputs, manifest = bundle
    raw = manifest.read_bytes()
    manifest.write_bytes(b'{"version":"ignored",' + raw[1:])
    assert "missing_or_invalid_manifest" in runner.readiness(manifest, inputs, repo)["blockers"]


def test_provenance_and_fetch_clock_are_required() -> None:
    frame = pd.DataFrame(
        {
            "session": [pd.Timestamp(DAY)],
            "symbol": ["AMD"],
            "source": ["unofficial"],
            "feed": ["sip"],
            "adjustment": ["split"],
            "open": [100.0],
            "high": [101.0],
            "low": [99.0],
            "close": [100.0],
            "volume": [1e6],
            "fetched_at": [pd.Timestamp("2026-12-01", tz="UTC")],
        }
    )
    with pytest.raises(ValueError, match="provenance"):
        runner._bar_frame(frame, "AMD")
    frame["source"] = "alpaca"
    frame["fetched_at"] = pd.Timestamp("2026-12-01")
    with pytest.raises(ValueError, match="timezone-aware"):
        runner._bar_frame(frame, "AMD")


def test_record_cli_preserves_capture_and_never_overwrites(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    observation_path = tmp_path / "observation.json"
    observation_path.write_text(candidate().observation.model_dump_json(), encoding="utf-8")
    journal = tmp_path / "journal"
    monkeypatch.setattr(
        runner.sys,
        "argv",
        [
            "run_peer_earnings",
            "record",
            "--observation",
            str(observation_path),
            "--journal",
            str(journal),
        ],
    )
    runner.main()
    result = json.loads(capsys.readouterr().out)
    obs, usable = evidence.read_receipt(Path(result["receipt"]))
    assert obs == candidate().observation
    assert usable
    with pytest.raises(FileExistsError):
        runner.main()


def test_receipt_manifest_hash_is_checked_on_the_same_bytes(tmp_path: Path) -> None:
    path = evidence.record(tmp_path, candidate().observation)
    with pytest.raises(ValueError, match="manifest hash"):
        evidence.read_receipt(path, expected_sha256="0" * 64)


@pytest.mark.parametrize("clock", ["2024-01-08T13:00:00", "not-a-date"])
def test_naive_or_invalid_realized_report_clock_blocks_readiness(
    bundle: tuple[Path, Path, Path],
    clock: str,
) -> None:
    repo, inputs, manifest = bundle
    data = json.loads(manifest.read_bytes())
    data["realized_reports"] = {"AMD": [clock]}
    write_json(manifest, data)
    assert "missing_or_invalid_manifest" in runner.readiness(manifest, inputs, repo)["blockers"]


@pytest.mark.parametrize("git_bytes", [b"a\nb\n", b"a\r\nb\r\n"])
@pytest.mark.parametrize("working_bytes", [b"a\nb\n", b"a\r\nb\r\n"])
def test_committed_check_accepts_equivalent_line_endings_but_not_content_edits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    git_bytes: bytes,
    working_bytes: bytes,
) -> None:
    monkeypatch.setattr(runner, "_git", lambda *_: SimpleNamespace(returncode=0, stdout=git_bytes))
    assert runner._committed(tmp_path, tmp_path / "config.yaml", working_bytes)
    assert not runner._committed(tmp_path, tmp_path / "config.yaml", working_bytes + b"changed")


def test_runtime_checks_actual_import_path_and_locked_packages(monkeypatch, tmp_path):
    assert not runner._runtime_blockers(runner.ROOT)
    monkeypatch.setattr(runner.engine, "__file__", str(tmp_path / "shadow.py"))
    assert any("runtime_module_path_mismatch" in b for b in runner._runtime_blockers(runner.ROOT))
    monkeypatch.setattr(runner.metadata, "version", lambda *_: "0.0.0-SYNTHETIC")
    assert any(
        "runtime_dependency_version_mismatch" in b for b in runner._runtime_blockers(runner.ROOT)
    )
