"""Offline readiness and guarded peer event study; never downloads or places orders.

readiness --manifest <json> --inputs <root>
test --manifest <json> --inputs <root> --output <new-directory>

The committed manifest and independent review must pin the exact engine content
and input bytes. No real test is authorized by a CLI override flag.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess  # nosec B404
import sys
import tomllib
from datetime import datetime
from importlib import metadata
from io import BytesIO
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import Field, ValidationError, field_validator

import semiedge
from semiedge import data as data_package
from semiedge import research as research_package
from semiedge.data import calendar as calendar_module
from semiedge.data import quality as quality_module
from semiedge.data.calendar import TradingCalendar
from semiedge.research import h6
from semiedge.research import peer_earnings as evidence
from semiedge.research import peer_earnings_engine as engine

ROOT = Path(__file__).resolve().parents[3]
SPEC = "docs/specifications/peer_earnings_v1.md"
CONTRACT = "docs/specifications/peer_earnings_engine_v1.md"
ENGINE_FILES = (
    "src/semiedge/__init__.py", "src/semiedge/data/__init__.py",
    "src/semiedge/research/__init__.py",
    SPEC, CONTRACT, "src/semiedge/research/peer_earnings.py",
    "src/semiedge/research/peer_earnings_engine.py", "src/semiedge/research/run_peer_earnings.py",
    "src/semiedge/research/h6.py", "src/semiedge/data/calendar.py",
    "src/semiedge/data/quality.py", "config/backtest.yaml", "pyproject.toml", "uv.lock",
)  # fmt: skip
SYMBOLS = frozenset(s for group in evidence.GROUPS for s in group) | {"SPY", "SMH"}


class FileRef(evidence.EvidenceModel):
    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Manifest(evidence.EvidenceModel):
    version: Literal["peer_earnings_v1"]
    engine_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    receipts: tuple[FileRef, ...] = Field(min_length=1)
    sources: tuple[FileRef, ...] = Field(min_length=1)
    bars: dict[str, FileRef]
    # Realized releases only flag contamination; they never establish historical eligibility.
    realized_reports: dict[str, tuple[datetime, ...]]
    review_path: str = Field(min_length=1)

    @field_validator("realized_reports")
    @classmethod
    def aware_realized_reports(
        cls, value: dict[str, tuple[datetime, ...]]
    ) -> dict[str, tuple[datetime, ...]]:
        if not set(value) <= SYMBOLS - {"SPY", "SMH"}:
            raise ValueError("unknown realized-report symbol")
        if any(t.tzinfo is None or t.utcoffset() is None for ts in value.values() for t in ts):
            raise ValueError("realized report clocks must be timezone-aware")
        return value


class Review(evidence.EvidenceModel):
    verdict: Literal["PASS"]
    provider: Literal["claude"]
    engine_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    review_url: str = Field(pattern=r"^https://github\.com/Ferrsir/semi-edge/pull/\d+#\S+$")
    # Reviewed statements require supporting narrative, not just a CLI switch.
    historical_availability_evidence: str = Field(min_length=40)
    source_rights_evidence: str = Field(min_length=40)


def _sha(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    executable = shutil.which("git")
    if executable is None:
        raise ValueError("git is required for committed research provenance")
    return subprocess.run(  # noqa: S603  # nosec B603
        [executable, "-C", str(root), *args],
        capture_output=True,
        check=False,
    )


def _inside(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()) or path == root.resolve():
        raise ValueError("input path escapes its declared root")
    return path


def _committed(root: Path, path: Path, body: bytes) -> bool:
    try:
        relative = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return False
    result = _git(root, "show", f"HEAD:{relative}")
    return result.returncode == 0 and result.stdout.replace(b"\r\n", b"\n") == body.replace(
        b"\r\n", b"\n"
    )


def engine_digest(root: Path) -> tuple[str, list[str]]:
    hashes: dict[str, str] = {}
    blockers = []
    for relative in ENGINE_FILES:
        path = root / relative
        try:
            body = path.read_bytes()
        except OSError:
            blockers.append(f"missing_engine_file:{relative}")
            continue
        hashes[relative] = _sha(body.replace(b"\r\n", b"\n"))
        if not _committed(root, path, body):
            blockers.append(f"uncommitted_engine_file:{relative}")
    return _sha(_canonical(hashes)), blockers


def _load_manifest(path: Path) -> Manifest:
    body = path.read_bytes()
    _strict_json(body)
    return Manifest.model_validate_json(body)


def _strict_json(body: bytes) -> None:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [key for key, _ in items]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate JSON field")
        return dict(items)

    value = json.loads(body, object_pairs_hook=pairs)
    _canonical(value)  # rejects non-finite JSON constants


def _check_inputs(
    manifest: Manifest,
    inputs: Path,
) -> tuple[list[engine.Candidate], list[str]]:
    blockers: list[str] = []
    references = [*manifest.receipts, *manifest.sources, *manifest.bars.values()]
    paths: set[str] = set()
    valid: dict[str, Path] = {}
    for ref in references:
        try:
            path = _inside(inputs, ref.path)
            key = str(path)
            if key in paths:
                blockers.append(f"duplicate_input_path:{ref.path}")
            paths.add(key)
            if _sha(path.read_bytes()) != ref.sha256:
                blockers.append(f"input_hash_mismatch:{ref.path}")
            else:
                valid[ref.path] = path
        except (OSError, ValueError):
            blockers.append(f"missing_or_unsafe_input:{ref.path}")
    if set(manifest.bars) != SYMBOLS:
        blockers.append("bar_symbol_coverage_must_be_exact_U16_SPY_SMH")
    source_hashes = {ref.sha256 for ref in manifest.sources if ref.path in valid}
    candidates = []
    for ref in manifest.receipts:
        if ref.path not in valid:
            continue
        try:
            observation, usable = evidence.read_receipt(valid[ref.path], expected_sha256=ref.sha256)
            required = {
                observation.announcement.release.sha256,
                observation.announcement.consensus.sha256,
                observation.peer_calendar.evidence.sha256,
            }
            if not required <= source_hashes:
                blockers.append(f"missing_raw_source_evidence:{ref.path}")
            candidates.append(engine.Candidate(observation, usable))
        except (ValueError, TypeError, KeyError):
            blockers.append(f"invalid_receipt:{ref.path}")
    ids = [evidence.assess(c.observation).event_id for c in candidates]
    if len(set(ids)) != len(ids):
        blockers.append("duplicate_event_identity")
    try:
        engine.validate_announcements(candidates)
    except ValueError:
        blockers.append("conflicting_announcement_population")
    return candidates, blockers


def readiness(manifest_path: Path, inputs: Path, root: Path = ROOT) -> dict[str, Any]:
    """Hash and inspect evidence only. Never parses a daily bar or computes a return."""
    digest, blockers = engine_digest(root)
    blockers.extend(_runtime_blockers(root))
    result: dict[str, Any] = {
        "ready": False,
        "blockers": blockers,
        "engine_sha256": digest,
        "python_version": sys.version,
    }
    try:
        body = manifest_path.read_bytes()
        manifest = _load_manifest(manifest_path)
    except (OSError, ValueError, ValidationError):
        blockers.append("missing_or_invalid_manifest")
        return result
    if not _committed(root, manifest_path, body):
        blockers.append("manifest_not_committed")
    if manifest.engine_sha256 != digest:
        blockers.append("manifest_engine_digest_mismatch")
    candidates, faults = _check_inputs(manifest, inputs)
    blockers.extend(faults)
    try:
        review_path = _inside(root, manifest.review_path)
        review_bytes = review_path.read_bytes()
        _strict_json(review_bytes)
        review = Review.model_validate_json(review_bytes)
        if not _committed(root, review_path, review_bytes):
            blockers.append("review_not_committed")
        if review.engine_sha256 != digest or review.manifest_sha256 != _sha(body):
            blockers.append("review_does_not_cover_exact_engine_and_inputs")
    except (OSError, ValueError, ValidationError):
        blockers.append("missing_or_invalid_independent_review")
    result.update(ready=not blockers, receipt_count=len(candidates), manifest_sha256=_sha(body))
    return result


def _runtime_blockers(root: Path) -> list[str]:
    modules = {
        "src/semiedge/__init__.py": semiedge.__file__,
        "src/semiedge/data/__init__.py": data_package.__file__,
        "src/semiedge/research/__init__.py": research_package.__file__,
        "src/semiedge/research/run_peer_earnings.py": __file__,
        "src/semiedge/research/peer_earnings.py": evidence.__file__,
        "src/semiedge/research/peer_earnings_engine.py": engine.__file__,
        "src/semiedge/research/h6.py": h6.__file__,
        "src/semiedge/data/calendar.py": calendar_module.__file__,
        "src/semiedge/data/quality.py": quality_module.__file__,
    }
    blockers = [
        f"runtime_module_path_mismatch:{relative}"
        for relative, actual in modules.items()
        if actual is None or Path(actual).resolve() != (root / relative).resolve()
    ]
    try:
        lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
        versions: dict[str, set[str]] = {}
        for package in lock["package"]:
            if "version" in package:
                versions.setdefault(package["name"], set()).add(package["version"])
        required: tuple[str, ...] = (
            "numpy",
            "pandas",
            "pyarrow",
            "exchange-calendars",
            "pydantic",
            "pydantic-core",
            "pyluach",
            "toolz",
            "python-dateutil",
            "six",
            "typing-extensions",
            "annotated-types",
            "typing-inspection",
            "tzdata",
            "korean-lunar-calendar",
        )
        for name in required:
            if versions[name] != {metadata.version(name)}:
                blockers.append(f"runtime_dependency_version_mismatch:{name}")
    except (OSError, ValueError, KeyError, metadata.PackageNotFoundError):
        blockers.append("runtime_dependency_verification_failed")
    return blockers


def run(manifest_path: Path, inputs: Path, output: Path, root: Path = ROOT) -> dict[str, Any]:
    """Refuse before parsing bars unless the exact committed research bundle is ready."""
    ready = readiness(manifest_path, inputs, root)
    if not ready["ready"]:
        raise ValueError("peer earnings test blocked: " + ", ".join(ready["blockers"]))
    if _sha(manifest_path.read_bytes()) != ready["manifest_sha256"]:
        raise ValueError("manifest changed after readiness")
    manifest = _load_manifest(manifest_path)
    candidates, faults = _check_inputs(manifest, inputs)
    if faults:
        raise ValueError("inputs changed after readiness")
    # Reserve the whole output directory before computing anything; never replace a result.
    output.mkdir(parents=True, exist_ok=False)
    (output / "attempt.json").write_bytes(_canonical(ready) + b"\n")
    cal = TradingCalendar("XNYS")
    sessions = cal.sessions_in_range(cal.previous_session(engine.TEST_START), engine.TEST_END)
    bars: dict[str, h6.Bars] = {}
    validation: dict[str, Any] = {}
    for symbol, ref in manifest.bars.items():
        path = _inside(inputs, ref.path)
        body = path.read_bytes()
        if _sha(body) != ref.sha256:
            raise ValueError("bar bytes changed before parsing")
        # Parse the exact verified bytes, avoiding a second filesystem read.
        frame = pd.read_parquet(
            BytesIO(body), filters=[("session", "<=", pd.Timestamp(engine.TEST_END))]
        )
        frame = _bar_frame(frame, symbol)
        clean, facts = h6.clean(frame, sessions)
        bars[symbol] = clean
        validation[symbol] = vars(facts)
    scored = engine.score(candidates, bars, sessions, manifest.realized_reports)
    result = engine.evaluate(scored, cal.sessions_in_range(engine.TEST_START, engine.TEST_END))
    result.update(provenance=ready, bar_validation=validation)
    scored.to_json(output / "events.json", orient="records", date_format="iso", indent=2)
    (output / "result.json").write_bytes(_canonical(result) + b"\n")
    return result


def _bar_frame(frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
    required = {"session", "symbol", "source", "feed", "adjustment", "fetched_at", *h6.FIELDS}
    if not required <= set(frame.columns) or frame.empty:
        raise ValueError("missing bar fields or empty daily cache")
    expected = {"symbol": symbol, "source": "alpaca", "feed": "sip", "adjustment": "split"}
    if any(set(frame[k].astype(str)) != {v} for k, v in expected.items()):
        raise ValueError("daily bar provenance mismatch")
    fetched = frame["fetched_at"]
    if not isinstance(fetched.dtype, pd.DatetimeTZDtype) or fetched.isna().any():
        raise ValueError("fetch timestamps must be present and timezone-aware")
    out = frame.copy()
    out.index = pd.DatetimeIndex(pd.to_datetime(out["session"]))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("readiness", "test"):
        child = sub.add_parser(command)
        child.add_argument("--manifest", type=Path, required=True)
        child.add_argument("--inputs", type=Path, required=True)
        if command == "test":
            child.add_argument("--output", type=Path, required=True)
    collect = sub.add_parser("record")
    collect.add_argument("--observation", type=Path, required=True)
    collect.add_argument("--journal", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "record":
        raw = args.observation.read_bytes()
        _strict_json(raw)
        observation = evidence.Observation.model_validate_json(raw)
        receipt = evidence.record(args.journal, observation)
        result = {"receipt": str(receipt), "event_id": evidence.assess(observation).event_id}
    elif args.command == "readiness":
        result = readiness(args.manifest, args.inputs)
    else:
        result = run(args.manifest, args.inputs, args.output)
    sys.stdout.write(json.dumps(result, sort_keys=True, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
