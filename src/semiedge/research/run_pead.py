"""Run ``pead_v1`` once (spec ``docs/specifications/pead_v1.md``).

``test --data-dir data/h6 --earnings data/pead/earnings --output <dir>``

Refuses to run unless:

- every U60H and SPY daily file matches the committed H6 validation report;
- the committed earnings validation report says the test may run, and every stored earnings
  response matches its hash there and in the manifest;
- the engine files are committed and unmodified.

Use ``preflight --data-dir data/h6 --earnings data/pead/earnings`` to check the
same input gates without loading OHLC values, scoring returns, or creating a result file.
The test scores every event and applies G1..G7. Run it once; the report records the engine commit.
Nothing here trades.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

from semiedge.data.calendar import TradingCalendar
from semiedge.research import earnings_history as eh
from semiedge.research import h6, pead
from semiedge.research.run_h5 import H5FailedError, _git, _sha, _write, committed, reading
from semiedge.research.run_h6 import check_inputs, load

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "docs/specifications/pead_v1.md"
BARS_FROM = date(2022, 12, 1)
ENGINE_PATHS = (
    "src/semiedge/research/pead.py", "src/semiedge/research/run_pead.py",
    "src/semiedge/research/earnings_history.py", "src/semiedge/research/h6.py",
    "src/semiedge/research/run_h6.py", "src/semiedge/research/run_h5.py", "src/semiedge/data",
    "pyproject.toml", "uv.lock",
)  # fmt: skip


class PeadFailedError(H5FailedError):
    """A rule of the spec stops the test (as opposed to a programming error)."""


def earnings_hashes() -> tuple[dict[str, str], list[str]]:
    """``symbol -> SHA-256`` and the source-unavailable list from the committed earnings report.

    Fails closed (F-1112) unless the report allows the test, every report symbol is a U60H
    symbol listed once, the hashed and unavailable symbols together are exactly U60H with no
    overlap, and at most ``eh.MAX_UNAVAILABLE`` are unavailable.
    """
    committed(eh.REPORT)
    with reading(str(eh.REPORT)):
        text = eh.REPORT.read_text(encoding="utf-8")
    if "\nTest may run: yes " not in text:
        raise PeadFailedError("the earnings validation report does not allow the test")
    pairs = re.findall(r"^\| ([A-Z.\-]+) \|.*`([0-9a-f]{64})` \|\s*$", text, re.M)
    hashes = dict(pairs)
    found = re.search(r"^Source-unavailable symbols \((\d+)\): (.*)$", text, re.M)
    if found is None:
        raise PeadFailedError("the earnings report has no source-unavailable line")
    listed = found.group(2).strip()
    unavailable = [] if listed == "none" else [s.strip() for s in listed.split(",")]
    universe = set(h6.U60H)
    problems = [
        len(hashes) != len(pairs),  # a symbol listed twice
        int(found.group(1)) != len(unavailable),
        not set(hashes) <= universe or not set(unavailable) <= universe,
        bool(set(hashes) & set(unavailable)),
        set(hashes) | set(unavailable) != universe,
        len(unavailable) > eh.MAX_UNAVAILABLE,
    ]
    if any(problems):
        raise PeadFailedError("the earnings report's symbol coverage is inconsistent")
    return hashes, unavailable


def load_events(earnings: Path) -> tuple[list[eh.Event], dict[str, Any]]:
    expected, unavailable = earnings_hashes()
    with reading(str(earnings)):
        manifest = eh.load_manifest(earnings)
    if set(manifest) != set(expected):  # F-1112: the stored responses are exactly the report's
        raise PeadFailedError("the manifest and the earnings report name different symbols")
    cal = TradingCalendar("XNYS")
    counts: dict[str, Any] = {"malformed": 0}
    events: list[eh.Event] = []
    empty, without_events = [], []
    for sym in h6.U60H:
        if sym not in expected:
            continue  # source-unavailable, listed in the report
        path = earnings / f"{sym}.json"
        with reading(str(path)):
            body = path.read_bytes()
        digest = hashlib.sha256(body).hexdigest()
        if digest != expected[sym] or digest != manifest[sym].get("sha256"):
            raise PeadFailedError(f"{sym}: stored earnings differ from the validated response")
        rows, malformed = eh.parse_rows(sym, body)
        counts["malformed"] += malformed
        found = eh.events(rows, cal, counts)
        if not rows and not malformed:
            empty.append(sym)
        if not found:
            without_events.append(sym)
        events.extend(found)
    counts.update(  # F-1114
        symbols_accepted=len(expected), source_unavailable=unavailable,
        source_unavailable_count=len(unavailable), symbols_with_empty_history=empty,
        symbols_with_no_test_events=without_events,
    )  # fmt: skip
    return events, counts


def verify_inputs(
    data_dir: Path, earnings: Path, report: dict[str, Any]
) -> tuple[list[eh.Event], dict[str, Any]]:
    """Verify frozen inputs without decoding prices or computing any returns."""
    committed(SPEC)
    status = _git("status", "--porcelain", "--", *ENGINE_PATHS)
    if status.returncode != 0:
        raise PeadFailedError("could not verify engine files against Git")
    if status.stdout.strip():
        raise PeadFailedError("engine files have uncommitted changes")
    head = _git("rev-parse", "--verify", "HEAD")
    if head.returncode != 0 or not head.stdout.strip():
        raise PeadFailedError("could not verify the engine commit")
    report["engine_commit"] = head.stdout.strip()
    report["spec_sha256"] = _sha(SPEC)
    check_inputs(data_dir)
    return load_events(earnings)


def run(data_dir: Path, earnings: Path, report: dict[str, Any]) -> None:
    events, counts = verify_inputs(data_dir, earnings, report)
    sessions = TradingCalendar("XNYS").sessions_in_range(BARS_FROM, eh.TEST_END)
    bars, facts = load(data_dir, sessions, until=eh.TEST_END)
    report["bar_validation"] = facts
    ev, no_reaction = pead.score(events, bars, sessions)
    counts["no_reaction"] = no_reaction
    for status in ("ok", "unscorable", "incomplete"):
        counts[status] = int((ev["status"] == status).sum())
    counts["signal"] = int(ev["signal"].sum())
    report["counts"] = counts
    test_sessions = [s for s in sessions if s >= eh.TEST_START]
    report.update(pead.gates(ev, no_reaction, test_sessions))
    report["tables"] = pead.report_tables(ev)
    report["returns_note"] = (
        "r is the market-adjusted price return (stock minus SPY, split-adjusted, no dividends); "
        "price_return is the stock's own price return, also without dividends"
    )
    report["verdict"] = "PASSED (G1-G7)" if report["gates"]["passes"] else "FAILED"


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("preflight", "test"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--data-dir", type=Path, required=True)
        cmd.add_argument("--earnings", type=Path, required=True)
        if name == "test":
            cmd.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.cmd == "preflight":
        provenance: dict[str, Any] = {}
        try:
            verify_inputs(args.data_dir, args.earnings, provenance)
        except H5FailedError as exc:
            raise SystemExit(f"Preflight blocked: {exc}") from None
        sys.stdout.write(json.dumps({"status": "inputs verified", **provenance}) + "\n")
        return
    if args.output.exists():
        raise SystemExit("output directory exists; refusing to overwrite")
    args.output.mkdir(parents=True)
    command = "python -m semiedge.research.run_pead " + " ".join(sys.argv[1:])
    report: dict[str, Any] = {"command": command, "spec": str(SPEC.relative_to(ROOT))}
    try:
        run(args.data_dir, args.earnings, report)
    except H5FailedError as exc:
        report["verdict"] = f"FAILED: {exc}"
    except Exception as exc:
        report["verdict"] = f"ERROR (not a result): {type(exc).__name__}: {exc}"
        _write(args.output / "pead_test.json", report)
        raise
    digest = _write(args.output / "pead_test.json", report)
    brief = {k: report.get(k) for k in ("verdict", "gates", "mean_r", "signal_ok_events",
                                        "returns_note")}  # fmt: skip  # F-1115
    sys.stdout.write(json.dumps({**brief, "report_sha256": digest}, default=str) + "\n")


if __name__ == "__main__":
    main()
