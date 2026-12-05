"""Synthetic local provenance only; no real cache or vendor requests."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pandas as pd
import pytest

from semiedge.data.schema import Adjustment, DataFeed, DataSource
from semiedge.data.store import ParquetBarStore
from semiedge.research import run_price_collection as runner


@pytest.fixture
def source(tmp_path, monkeypatch):
    frame = pd.DataFrame(
        {"open": [100.0], "high": [101.0], "low": [99.0], "close": [100.0], "volume": [1000.0]},
        index=pd.DatetimeIndex(["2026-01-02"], name="session", dtype="datetime64[ns]"),
    )
    store = ParquetBarStore(tmp_path)
    store.write(
        "SPY",
        frame,
        feed=DataFeed.SIP,
        adjustment=Adjustment.SPLIT,
        source=DataSource.ALPACA,
        fetched_at=datetime(2026, 1, 3, tzinfo=UTC),
    )
    monkeypatch.setattr(runner.collection, "SYMBOLS", ("SPY",))
    return tmp_path, store._path("SPY", DataFeed.SIP, Adjustment.SPLIT)


def test_metadata_inventory_binds_provenance_and_hash_without_prices(source):
    root, path = source
    item = runner._inventory(root, etf_data_dir=root)["SPY"]
    assert item["rows"] == 1
    assert item["first"] == item["last"] == "2026-01-02"
    assert item["sha256"] == runner._sha(path.read_bytes())
    assert item["source"] == "alpaca"
    assert item["feed"] == "sip"


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("source", "fixture"),
        ("feed", "iex"),
        ("adjustment", "all"),
        ("fetched_at", datetime(2099, 1, 1, tzinfo=UTC)),
    ],
)
def test_invalid_or_future_provenance_refuses(source, field, bad):
    root, path = source
    raw = pd.read_parquet(path)
    raw[field] = bad
    raw.to_parquet(path)
    with pytest.raises(ValueError, match=r"provenance|clock"):
        runner._inventory(root, etf_data_dir=root)


def test_changed_source_during_metadata_read_refuses(source, monkeypatch):
    root, _ = source
    hashes = iter(("a" * 64, "b" * 64))
    monkeypatch.setattr(runner, "_sha", lambda _: next(hashes))
    with pytest.raises(ValueError, match="changed"):
        runner._inventory(root, etf_data_dir=root)


def test_exclusive_output_and_invalid_json_fail_closed(tmp_path):
    path = tmp_path / "report.json"
    runner._write(path, {"model_fit_performed": False})
    with pytest.raises(FileExistsError):
        runner._write(path, {"overwritten": True})
    assert json.loads(path.read_text())["model_fit_performed"] is False
    path.write_text('{"schema":1,"schema":2}')
    with pytest.raises(ValueError, match="duplicate"):
        runner._json(path)


def test_missing_review_refuses_before_any_candidate_parse(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "_committed", lambda *_: {})
    monkeypatch.setattr(runner, "manifest", lambda *_, **__: {})
    monkeypatch.setattr(
        runner.collection,
        "prepare",
        lambda *_: pytest.fail("price candidates parsed without review"),
    )
    with pytest.raises(ValueError, match="review required"):
        runner.run(
            tmp_path,
            tmp_path / "manifest.json",
            tmp_path / "review.json",
            etf_data_dir=tmp_path,
            review_artifact=tmp_path / "artifact.jsonl",
        )


def test_etf_source_is_explicit_without_main_cache_fallback(source, tmp_path):
    root, _ = source
    empty = tmp_path / "missing-etf-root"
    with pytest.raises(FileNotFoundError):
        runner._inventory(root, etf_data_dir=empty)
    item = runner._inventory(empty, etf_data_dir=root)["SPY"]
    assert item["cache"] == "etf_snapshot"


def test_review_marker_alone_cannot_unlock_input_manifest(tmp_path):
    path = tmp_path / "synthetic-review.jsonl"
    event = {
        "type": "result",
        "is_error": False,
        "subtype": "success",
        "result": "PASS code only; no input coverage approval",
    }
    path.write_text(json.dumps(event) + "\n")
    review = {"review_artifact_sha256": runner._sha(path.read_bytes()), "manifest_sha256": "a" * 64}
    with pytest.raises(ValueError, match="exact coverage"):
        runner._verify_review_artifact(path, review)
    event["result"] = "COVERAGE_INPUT_VERDICT: PASS " + "a" * 64
    path.write_text(json.dumps(event) + "\n")
    review["review_artifact_sha256"] = runner._sha(path.read_bytes())
    runner._verify_review_artifact(path, review)  # Synthetic artifact validates the reader only.


@pytest.mark.parametrize("fault", ["dirty", "source_bytes", "runtime"])
def test_code_freeze_refuses_dirty_changed_or_wrong_runtime(monkeypatch, fault):
    name = "src/semiedge/__init__.py"
    original = (runner.ROOT / name).read_text().replace("\r\n", "\n")

    def git(root, *args):
        if args[0] == "ls-files":
            return name + "\n"
        if args[0] == "status":
            return " M src/changed.py" if fault == "dirty" else ""
        return "different" if fault == "source_bytes" else original

    monkeypatch.setattr(runner, "_git", git)
    monkeypatch.setattr(runner.importlib.metadata, "version", lambda _: "not-the-locked-version")
    with pytest.raises(ValueError, match=r"clean committed|committed bytes|runtime"):
        runner._code(runner.ROOT)


@pytest.mark.parametrize("fault", [None, "bad_hash", "no_input_digest", "error_result"])
def test_synthetic_runner_binds_reader_and_review_before_coverage(
    source, tmp_path, monkeypatch, fault
):
    root, _ = source
    frozen = {
        "engine": {"sha256": "e" * 64, "files": {"config/backtest.yaml": "d" * 64}},
        "inputs": runner._inventory(root, etf_data_dir=root),
    }
    fingerprint = runner.collection.digest(frozen)
    artifact = tmp_path / "synthetic-approval-artifact.jsonl"
    event = {
        "type": "result",
        "is_error": fault == "error_result",
        "subtype": "success",
        "result": "PASS code-only"
        if fault == "no_input_digest"
        else "COVERAGE_INPUT_VERDICT: PASS " + fingerprint,
    }
    artifact.write_text(json.dumps(event) + "\n")
    review = {
        "schema": "price_collection_review_v1",
        "scope": "coverage_only",
        "verdict": "PASS",
        "manifest_sha256": fingerprint,
        "engine_sha256": "e" * 64,
        "review_comment_url": "https://github.com/Ferrsir/semi-edge/pull/1#issuecomment-1",
        "review_artifact_sha256": "0" * 64
        if fault == "bad_hash"
        else runner._sha(artifact.read_bytes()),
    }
    monkeypatch.setattr(runner, "manifest", lambda *_, **__: frozen)
    monkeypatch.setattr(
        runner, "_committed", lambda path, _: frozen if path.name == "manifest.json" else review
    )
    parsed = []
    monkeypatch.setattr(
        runner.collection,
        "prepare",
        lambda frames: parsed.append(frames) or SimpleNamespace(validation={}),
    )
    monkeypatch.setattr(runner, "build_tape", lambda *_, **__: [])
    if fault:
        with pytest.raises(ValueError, match=r"artifact|coverage"):
            runner.run(
                root,
                tmp_path / "manifest.json",
                tmp_path / "review.json",
                etf_data_dir=root,
                review_artifact=artifact,
            )
        assert not parsed
    else:
        report, tape = runner.run(
            root,
            tmp_path / "manifest.json",
            tmp_path / "review.json",
            etf_data_dir=root,
            review_artifact=artifact,
        )
        assert not tape
        assert not report["model_fit_performed"]
        assert list(parsed[0]) == ["SPY"]
