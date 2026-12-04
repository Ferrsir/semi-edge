"""Offline descriptive baseline replay; only verified local Alpaca SIP split-adjusted files.

Example: python -m semiedge.research.run_core_exposure --data-dir data/core-exposure
--start 2016-01-04 --end 2026-12-02 --output data/reports/core-exposure/run.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from semiedge.backtest.core_exposure import replay
from semiedge.config.loader import load_app_config, load_backtest_settings, load_risk_profile
from semiedge.data.calendar import TradingCalendar
from semiedge.data.schema import Adjustment, DataFeed, DataSource
from semiedge.data.store import ParquetBarStore
from semiedge.research.run_h5 import _git
from semiedge.strategy.core_exposure import SYMBOLS

ROOT = Path(__file__).resolve().parents[3]
ENGINE_PATHS = (
    "src/semiedge",
    "config",
    "pyproject.toml",
    "uv.lock",
    "docs/specifications/core_exposure_v1.md",
)


def run(data_dir: Path, start: date, end: date, command: str) -> dict[str, Any]:
    status = _git("status", "--porcelain", "--", *ENGINE_PATHS)
    if status.returncode or status.stdout.strip():
        raise ValueError("engine/config must be committed and unmodified before a market run")
    head = _git("rev-parse", "HEAD")
    if head.returncode:
        raise ValueError("cannot establish engine commit")
    app = load_app_config(ROOT / "config")
    cal = TradingCalendar(app.data.calendar)
    if end > cal.last_completed_session(datetime.now(UTC), app.data.bar_settle_minutes):
        raise ValueError("end must be a completed session")
    risk = load_risk_profile(ROOT / "config", "5k")
    costs = load_backtest_settings(ROOT / "config").costs
    if costs.slippage_bps != 10:
        raise ValueError("frozen baseline requires 10 bps per side")
    if any((costs.commission_per_share, costs.commission_per_order, costs.sell_fee_rate)):
        raise ValueError("frozen baseline requires zero commissions and fees")
    frames, manifest = {}, {}
    store = ParquetBarStore(data_dir)
    for symbol in SYMBOLS:
        path = data_dir / "raw/bars/daily/feed=sip/adjustment=split" / f"{symbol}.parquet"
        if store._path(symbol, DataFeed.SIP, Adjustment.SPLIT) != path.resolve():
            raise ValueError("hashed input path differs from the store read path")
        if not path.is_file():
            raise ValueError(
                f"missing required input: {symbol} Alpaca SIP split-adjusted daily bars"
            )
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        stored = store.read(symbol, feed=DataFeed.SIP, adjustment=Adjustment.SPLIT)
        if stored is None or stored.source is not DataSource.ALPACA:
            raise ValueError(f"{symbol}: verified Alpaca source required")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"{symbol}: input changed while reading")
        if stored.frame.index[0].date() > start or stored.frame.index[-1].date() < end:
            raise ValueError(f"{symbol}: input does not cover the requested interval")
        frames[symbol] = stored.frame.loc[: end.isoformat()]
        manifest[symbol] = {
            "sha256": digest,
            "fetched_at": stored.fetched_at.isoformat(),
            "source": stored.source.value,
            "feed": "sip",
            "adjustment": "split",
        }
    report = replay(frames, start, end, risk, costs)
    report.update(
        command=command,
        engine_commit=head.stdout.strip(),
        inputs=manifest,
        start=start.isoformat(),
        end=end.isoformat(),
        initial_equity=5000.0,
        risk=risk.model_dump(mode="json"),
        costs=costs.model_dump(mode="json"),
        spec_sha256=hashlib.sha256(
            (ROOT / "docs/specifications/core_exposure_v1.md").read_bytes()
        ).hexdigest(),
        vendor_expense_included=False,
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2016, 1, 4))
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("output exists; refusing to overwrite")
    command = (
        f"python -m semiedge.research.run_core_exposure --data-dir {str(args.data_dir)!r} "
        f"--start {args.start} --end {args.end} --output {str(args.output)!r}"
    )
    try:
        result = run(args.data_dir, args.start, args.end, command)
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Replay refused: {exc}") from None
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, allow_nan=False, sort_keys=True, indent=2, default=str)
    print(json.dumps({k: result[k] for k in ("summary", "benchmark_75pct_spy", "labels")}))  # noqa: T201


if __name__ == "__main__":
    main()
