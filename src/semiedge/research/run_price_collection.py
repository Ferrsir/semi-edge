"""Local metadata freeze and independently reviewed coverage; no network, fitting or orders."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import platform
import re
import subprocess
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq

from semiedge.config.loader import load_backtest_settings, load_risk_profile, read_strict_yaml
from semiedge.config.models import UniverseConfig
from semiedge.data.schema import Adjustment, DataFeed, DataSource
from semiedge.data.store import ParquetBarStore
from semiedge.research import price_collection as collection
from semiedge.research.peer_native_replay import validate_settings
from semiedge.research.price_collection_coverage import coverage
from semiedge.research.price_collection_labels import build_tape

ROOT = Path(__file__).resolve().parents[3]
RUNTIME = (
    "numpy",
    "pandas",
    "pyarrow",
    "exchange-calendars",
    "pydantic",
    "pydantic-core",
    "pyluach",
    "toolz",
    "tzdata",
    "python-dateutil",
    "six",
    "korean-lunar-calendar",
)


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True)  # noqa: S603,S607 - fixed executable and argument array
    return result.stdout.decode("utf-8")


def _json(path: Path) -> dict[str, Any]:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        if len({key for key, _ in items}) != len(items):
            raise ValueError("duplicate manifest JSON key")
        return dict(items)

    with path.open("rb") as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("manifest/review is oversized")
    data = json.loads(raw, object_pairs_hook=pairs)
    json.dumps(data, allow_nan=False)
    if not isinstance(data, dict):
        raise ValueError("manifest/review object required")
    return data


def _code(root: Path) -> dict[str, Any]:
    paths = _git(
        root, "ls-files", "src", "config", "docs/specifications", "pyproject.toml", "uv.lock"
    ).splitlines()
    if (
        not paths
        or _git(
            root,
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--",
            "src",
            "config",
            "docs/specifications",
            "pyproject.toml",
            "uv.lock",
        ).strip()
    ):
        raise ValueError("coverage requires clean committed source/config/spec/lock")
    files = {}
    for relative in paths:
        actual = (root / relative).read_bytes().replace(b"\r\n", b"\n")
        if actual.decode() != _git(root, "show", f"HEAD:{relative}").replace("\r\n", "\n"):
            raise ValueError("coverage source differs from committed bytes")
        files[relative] = _sha(actual)
    source = (root / "src/semiedge").resolve()
    for name, module in tuple(sys.modules.items()):
        filename = getattr(module, "__file__", None)
        if (name == "semiedge" or name.startswith("semiedge.")) and (
            filename is None or not Path(filename).resolve().is_relative_to(source)
        ):
            raise ValueError("imported source path differs from reviewed checkout")
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    versions = {"python": platform.python_version()}
    for name in RUNTIME:
        locked = {p["version"] for p in lock["package"] if p["name"] == name}
        actual_version = importlib.metadata.version(name)
        if locked != {actual_version}:
            raise ValueError("missing/ambiguous/mismatched locked runtime")
        versions[name] = actual_version
    return {
        "files": files,
        "runtime": versions,
        "sha256": collection.digest({"files": files, "runtime": versions}),
    }


def _inventory(data_dir: Path, *, etf_data_dir: Path) -> dict[str, Any]:
    out = {}
    now = datetime.now(UTC)
    for symbol in collection.SYMBOLS:
        cache = "etf_snapshot" if symbol in ("SPY", "QQQ", "IWM") else "equity_cache"
        root = (etf_data_dir if cache == "etf_snapshot" else data_dir).resolve()
        relative = f"raw/bars/daily/feed=sip/adjustment=split/{symbol}.parquet"
        path = root / relative
        if not path.resolve().is_relative_to(root):
            raise ValueError("cache input escapes the declared root")
        before = _sha(path.read_bytes())
        parquet = pq.ParquetFile(path)
        provenance = parquet.read(
            columns=["source", "feed", "adjustment", "fetched_at"]
        ).to_pandas()
        if (
            provenance.empty
            or provenance.isna().any().any()
            or not provenance["source"].eq("alpaca").all()
            or not provenance["feed"].eq("sip").all()
            or not provenance["adjustment"].eq("split").all()
        ):
            raise ValueError("approved Alpaca SIP split provenance required")
        times = pd.DatetimeIndex(provenance["fetched_at"])
        if times.tz is None or times.hasnans or times.max().to_pydatetime() > now:
            raise ValueError("invalid or future source receipt clock")
        index = parquet.schema.names.index("session")
        stats = [
            parquet.metadata.row_group(i).column(index).statistics
            for i in range(parquet.num_row_groups)
        ]
        if not stats or any(s is None or not s.has_min_max for s in stats):
            raise ValueError("session coverage metadata required before price parse")
        if _sha(path.read_bytes()) != before:
            raise ValueError("source changed during metadata inspection")
        out[symbol] = {
            "cache": cache,
            "path": relative,
            "sha256": before,
            "rows": parquet.metadata.num_rows,
            "first": min(pd.Timestamp(s.min).date() for s in stats).isoformat(),
            "last": max(pd.Timestamp(s.max).date() for s in stats).isoformat(),
            "source": "alpaca",
            "feed": "sip",
            "adjustment": "split",
            "fetched_at_min": times.min().isoformat(),
            "fetched_at_max": times.max().isoformat(),
        }
    return out


def manifest(data_dir: Path, *, etf_data_dir: Path, root: Path = ROOT) -> dict[str, Any]:
    for directory, expected in (
        (root / "config", collection.U16),
        (root / "config/u80", collection.U80),
    ):
        universe = UniverseConfig.model_validate(read_strict_yaml(directory / "universe.yaml"))
        actual = tuple(m.symbol for m in universe.members if m.role == "tradable")
        if actual != expected:
            raise ValueError("configuration differs from frozen collection universe/order")
    costs = load_backtest_settings(root / "config").costs
    validate_settings(load_risk_profile(root / "config", "5k"), costs)
    if costs.slippage_bps != 10:
        raise ValueError("base labels require the frozen 10 bps cost artifact")
    return {
        "schema": "price_collection_manifest_v1",
        "sample_start": collection.START.isoformat(),
        "sample_end": collection.END.isoformat(),
        "engine": _code(root),
        "inputs": _inventory(data_dir, etf_data_dir=etf_data_dir),
        "alias_table": {},
        "alias_sha256": collection.digest({}),
        "scope": "source metadata assertions for coverage review; not economic readiness",
    }


def _committed(path: Path, root: Path) -> dict[str, Any]:
    relative = path.resolve().relative_to(root.resolve()).as_posix()
    value = _json(path)
    if json.loads(_git(root, "show", f"HEAD:{relative}")) != value:
        raise ValueError("manifest/review differs from committed evidence")
    return value


def run(
    data_dir: Path,
    manifest_path: Path,
    review_path: Path,
    *,
    etf_data_dir: Path,
    review_artifact: Path,
    root: Path = ROOT,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    frozen, review = _committed(manifest_path, root), _committed(review_path, root)
    current = manifest(data_dir, etf_data_dir=etf_data_dir, root=root)
    if current != frozen:
        raise ValueError("exact reviewed source/code/runtime manifest mismatch")
    required = {
        "schema",
        "scope",
        "verdict",
        "manifest_sha256",
        "engine_sha256",
        "review_comment_url",
        "review_artifact_sha256",
    }
    if (
        set(review) != required
        or review["schema"] != "price_collection_review_v1"
        or review["scope"] != "coverage_only"
        or review["verdict"] != "PASS"
        or review["manifest_sha256"] != collection.digest(frozen)
        or review["engine_sha256"] != frozen["engine"]["sha256"]
        or not isinstance(review["review_comment_url"], str)
        or re.fullmatch(
            r"https://github\.com/Ferrsir/semi-edge/pull/[1-9][0-9]*#issuecomment-[1-9][0-9]*",
            review["review_comment_url"],
        )
        is None
        or not isinstance(review["review_artifact_sha256"], str)
        or re.fullmatch(r"[0-9a-f]{64}", review["review_artifact_sha256"]) is None
    ):
        raise ValueError("genuine exact-input/code coverage review required")
    _verify_review_artifact(review_artifact, review)
    frames = {}
    for symbol, item in frozen["inputs"].items():
        cache_root = etf_data_dir if item["cache"] == "etf_snapshot" else data_dir
        store = ParquetBarStore(cache_root)
        path = cache_root / item["path"]
        if (
            store._path(symbol, DataFeed.SIP, Adjustment.SPLIT) != path.resolve()
            or _sha(path.read_bytes()) != item["sha256"]
        ):
            raise ValueError("hashed source differs from reader path or bytes")
        bars = store.read(symbol, feed=DataFeed.SIP, adjustment=Adjustment.SPLIT)
        if (
            bars is None
            or bars.source is not DataSource.ALPACA
            or _sha(path.read_bytes()) != item["sha256"]
        ):
            raise ValueError("source unavailable or changed while parsing")
        frames[symbol] = bars.frame.loc[collection.START.isoformat() : collection.END.isoformat()]
    # Recheck source and review identity after reading, before any candidate/label generation.
    if (
        _committed(manifest_path, root) != frozen
        or _committed(review_path, root) != review
        or manifest(data_dir, etf_data_dir=etf_data_dir, root=root) != frozen
    ):
        raise ValueError("coverage evidence changed during read")
    prepared = collection.prepare(frames)
    tape = build_tape(
        prepared,
        source_identities={s: item["sha256"] for s, item in frozen["inputs"].items()},
        cost_artifact_sha256=frozen["engine"]["files"]["config/backtest.yaml"],
    )
    report = coverage(tape)
    if (
        manifest(data_dir, etf_data_dir=etf_data_dir, root=root) != frozen
        or _committed(review_path, root) != review
    ):
        raise ValueError("coverage evidence changed during generation")
    report.update(
        input_manifest_sha256=collection.digest(frozen),
        engine_sha256=frozen["engine"]["sha256"],
        validation=prepared.validation,
        review_comment_url=review["review_comment_url"],
    )
    return report, tape


def _verify_review_artifact(path: Path, review: dict[str, Any]) -> None:
    with path.open("rb") as stream:
        raw = stream.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024 or _sha(raw) != review["review_artifact_sha256"]:
        raise ValueError("coverage review artifact hash mismatch")
    results = [
        event for line in raw.splitlines() if (event := json.loads(line)).get("type") == "result"
    ]
    if (
        len(results) != 1
        or results[0].get("is_error") is not False
        or results[0].get("subtype") != "success"
    ):
        raise ValueError("successful authentic review artifact required")
    body = results[0].get("result", "")
    marker = "COVERAGE_INPUT_VERDICT: PASS " + review["manifest_sha256"]
    if not isinstance(body, str) or marker not in body.splitlines():
        raise ValueError("review artifact does not approve the exact coverage input manifest")


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(
            value,
            stream,
            indent=2,
            sort_keys=True,
            allow_nan=False,
            default=lambda t: t.isoformat(),
        )
        stream.write("\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("manifest", "coverage"))
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--etf-data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--review", type=Path)
    parser.add_argument("--review-artifact", type=Path)
    args = parser.parse_args()
    if args.operation == "manifest":
        _write(args.output, manifest(args.data_dir, etf_data_dir=args.etf_data_dir))
    else:
        if args.manifest is None or args.review is None or args.review_artifact is None:
            raise SystemExit("coverage requires a committed exact-input/code manifest and review")
        args.output.mkdir(parents=True, exist_ok=False)
        _write(
            args.output / "attempt.json",
            {"started_at": datetime.now(UTC), "operation": "coverage_only"},
        )
        report, tape = run(
            args.data_dir,
            args.manifest,
            args.review,
            etf_data_dir=args.etf_data_dir,
            review_artifact=args.review_artifact,
        )
        _write(args.output / "candidates.json", tape)
        _write(args.output / "coverage.json", report)
        sys.stdout.write(
            json.dumps(
                {
                    k: report[k]
                    for k in (
                        "raw_trigger_count",
                        "folds_meeting_count_gates",
                        "model_fit_performed",
                        "model_ready",
                    )
                }
            )
            + "\n"
        )


if __name__ == "__main__":
    main()
