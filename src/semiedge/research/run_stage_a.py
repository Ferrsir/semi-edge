"""Run Stage A of the lead-lag plan on the discovery block and write its report (descriptive).

``python -m semiedge.research.run_stage_a --data-dir data --output <new dir>``

Reads only the 1-minute split-adjusted SIP cache for 2019-01-02..2022-12-30 (block D). Refuses to
run without the committed validation report, as the plan requires.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from semiedge.data.calendar import TradingCalendar
from semiedge.data.schema import Adjustment, DataFeed
from semiedge.research import leadlag_stage_a as sa
from semiedge.research.minute_validation import load_minute_frames

STOCKS = (
    "NVDA",
    "AMD",
    "AVGO",
    "MU",
    "MRVL",
    "INTC",
    "TSM",
    "ASML",
    "AMAT",
    "LRCX",
    "KLAC",
    "CDNS",
    "SNPS",
    "ANET",
    "VRT",
    "SMCI",
)
INDEXES = ("SMH", "QQQ")
START, END = date(2019, 1, 2), date(2022, 12, 30)
VALIDATION = Path("docs/research/evidence/minute-validation-discovery.md")


def _rounded(value: float) -> float | None:
    return None if not np.isfinite(value) else round(float(value), 4)


def _five_lags() -> tuple[int, ...]:
    return (-2, -1, 0, 1, 2)


def _committed_hashes() -> dict[str, str]:
    """F-286: the validation report must be committed, unmodified, with a hash per symbol."""
    git = shutil.which("git")
    if git is None:
        raise SystemExit("git is required to confirm the validation report is committed")
    tracked = subprocess.run(  # noqa: S603 - fixed argv, no user input
        [git, "ls-files", "--error-unmatch", str(VALIDATION)], capture_output=True, check=False
    )
    clean = subprocess.run(  # noqa: S603 - fixed argv, no user input
        [git, "diff", "--quiet", "HEAD", "--", str(VALIDATION)], check=False
    )
    if tracked.returncode != 0 or clean.returncode != 0:
        raise SystemExit("the validation report must be committed and unmodified (plan, step 3)")
    pattern = r"^\| ([A-Z]+) \|.*`([0-9a-f]{16})` \|\s*$"
    rows = re.findall(pattern, VALIDATION.read_text("utf-8"), re.M)
    return dict(rows)


def _check_inputs(data_dir: Path, symbols: tuple[str, ...], expected: dict[str, str]) -> None:
    """F-286/F-287: every input matches its validated hash and holds block D bars only."""
    import pandas as pd  # noqa: PLC0415

    base = data_dir / "raw" / "bars" / "1min" / "feed=sip" / "adjustment=split"
    lo = pd.Timestamp(START.isoformat(), tz="America/New_York")
    hi = pd.Timestamp(END.isoformat(), tz="America/New_York") + pd.Timedelta(days=1)
    for sym in symbols:
        path = base / f"{sym}.parquet"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if expected.get(sym) != digest[:16]:
            raise SystemExit(f"{sym}: input differs from the validated file")
        index = pd.read_parquet(path, columns=[]).index  # timestamps only, no observations
        if len(index) == 0 or index.min() < lo or index.max() >= hi:
            raise SystemExit(f"{sym}: the cache holds bars outside block D; refusing to read it")


def run(data_dir: Path, complete_share: float) -> dict[str, Any]:
    expected = _committed_hashes()
    _check_inputs(data_dir, (*STOCKS, *INDEXES), expected)
    cal = TradingCalendar("XNYS")
    sessions = cal.sessions_in_range(START, END)
    loaded = load_minute_frames(
        data_dir, (*STOCKS, *INDEXES), feed=DataFeed.SIP, adjustment=Adjustment.SPLIT
    )
    frames = {s: v[0] for s, v in loaded.items()}
    panel = sa.build_panel(frames, (*STOCKS, *INDEXES), sessions, cal)
    q = panel.returns["QQQ"]
    draws = sa.bootstrap_days(len(sessions))
    pairs: dict[str, Any] = {}
    residual_by_year: dict[str, dict[str, Any]] = {}
    years = sorted({s.year for s in sessions})
    year_rows = {yr: np.array([s.year == yr for s in sessions]) for yr in years}
    for i, a in enumerate(STOCKS):
        for b in STOCKS[i + 1 :]:  # each unordered pair once; both directions recorded
            f = sa.pair_factor(panel, STOCKS, a, b)
            mpd = panel.minutes_per_day
            ea, ska = sa.residuals(panel.returns[a], q, f, mpd, complete_share=complete_share)
            eb, skb = sa.residuals(panel.returns[b], q, f, mpd, complete_share=complete_share)
            five_a, five_b = sa.to_five(ea), sa.to_five(eb)
            for yr, rows in year_rows.items():  # F-289/F-297: yearly residual correlations
                mat, cnt = sa.contemporaneous({a: ea, b: eb}, (a, b), rows)
                mat5, cnt5 = sa.contemporaneous({a: five_a, b: five_b}, (a, b), rows)
                residual_by_year.setdefault(str(yr), {})[f"{a}|{b}"] = {
                    "corr": _rounded(mat.to_numpy()[0, 1]),
                    "n_by_day": cnt[f"{min(a, b)}|{max(a, b)}"],
                    "five_minute_corr": _rounded(mat5.to_numpy()[0, 1]),
                    "five_minute_n_by_day": cnt5[f"{min(a, b)}|{max(a, b)}"],
                }
            for x, y, lead, follow, sx, sy in ((ea, eb, a, b, ska, skb), (eb, ea, b, a, skb, ska)):
                pairs[f"{lead}->{follow}"] = {
                    "minute": sa.xcorr(x, y, draws),
                    "five_minute": sa.xcorr(sa.to_five(x), sa.to_five(y), draws, _five_lags()),
                    "skipped": {"leader": sx, "follower": sy},
                }
    leaders: dict[str, Any] = {}
    for b in STOCKS:
        mpd = panel.minutes_per_day
        eb, skb = sa.residuals(panel.returns[b], q, None, mpd, complete_share=complete_share)
        sector = sa.pair_factor(panel, STOCKS, b, b, minimum=11)  # the 15 other stocks
        for name, series in (("SECTOR", sector), ("SMH", panel.returns["SMH"])):
            el, skl = sa.residuals(series, q, None, mpd, complete_share=complete_share)
            leaders[f"{name}->{b}"] = {
                "minute": sa.xcorr(el, eb, draws),
                "five_minute": sa.xcorr(sa.to_five(el), sa.to_five(eb), draws, _five_lags()),
                "skipped": {"leader": skl, "follower": skb},
            }
    raw_by_year: dict[str, Any] = {}
    five_by_year: dict[str, Any] = {}
    five = {s: sa.to_five(v) for s, v in panel.returns.items()}
    for yr, rows in year_rows.items():
        mat, cnt = sa.contemporaneous(panel.returns, (*STOCKS, *INDEXES), rows)
        raw_by_year[str(yr)] = {"corr": mat.round(4).to_dict(), "n_by_day": cnt}
        mat5, cnt5 = sa.contemporaneous(five, (*STOCKS, *INDEXES), rows)
        five_by_year[str(yr)] = {"corr": mat5.round(4).to_dict(), "n_by_day": cnt5}
    return {
        "block": [START.isoformat(), END.isoformat()],
        "complete_share": complete_share,
        "sessions": len(sessions),
        "inputs": {s: v[1] for s, v in loaded.items()},  # SHA-256 of every file read
        "bootstrap": {"resamples": sa.BOOTSTRAP, "seed": sa.SEED, "unit": "whole days"},
        "pairs": pairs,
        "leaders": leaders,
        "raw_correlation_by_year": raw_by_year,
        "residual_correlation_by_year": residual_by_year,
        "five_minute_correlation_by_year": five_by_year,
    }


def summary(report: dict[str, Any]) -> str:
    """Descriptive summary: where each relation's cross-correlation peaks."""
    rows = []
    for name, r in {**report["pairs"], **report["leaders"]}.items():
        m = r["minute"]
        if m.get("empty") or m.get("undefined"):
            continue
        lagged = {lag: c for lag, c in zip(m["lags"], m["corr"], strict=True) if lag > 0}
        best_pos = max(lagged, key=lambda k: lagged[k])
        i = m["lags"].index(best_pos)
        rows.append(
            (name, m["peak_lag"], m["peak_corr"], best_pos, m["corr"][i], m["lo"][i], m["hi"][i])
        )
    rows.sort(key=lambda t: -t[4])
    peak0 = sum(1 for r in rows if r[1] == 0)
    lines = [
        "# Lead-lag Stage A (descriptive; selects nothing)",
        "",
        f"Block D {report['block'][0]}..{report['block'][1]}, {report['sessions']} sessions. "
        f"{len(rows)} relations. Peak absolute cross-correlation at lag 0 for {peak0} of them.",
        "",
        "Largest correlations at a positive lag (leader's residual at m, follower's at m+L), "
        "with day-block bootstrap 95% intervals:",
        "",
        "| Relation | Peak lag | Peak corr | Best L>0 | corr at L | 95% interval |",
        "|---|---|---|---|---|---|",
    ]
    for name, pl, pc, bl, c, lo, hi in rows[:25]:
        lines.append(f"| {name} | {pl} | {pc:+.4f} | {bl} | {c:+.4f} | {lo:+.4f}..{hi:+.4f} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.output.exists():
        raise SystemExit("output directory exists; refusing to overwrite")
    args.output.mkdir(parents=True)
    for version, share in (("v1", 1.0), ("v2", 0.95)):  # plan change log, 2026-11-29
        report = run(args.data_dir, share)
        (args.output / f"stage_a_{version}.json").write_text(json.dumps(report), encoding="utf-8")
        head = f"Version {version} (complete session = {share:.0%} of minutes)"
        text = head + "\n\n" + summary(report)
        (args.output / f"stage_a_{version}.md").write_text(text, encoding="utf-8")
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
