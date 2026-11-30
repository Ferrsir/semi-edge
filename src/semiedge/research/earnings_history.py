"""Alpha Vantage ``EARNINGS`` history for ``pead_v1`` (spec ``docs/specifications/pead_v1.md``).

``fetch``  one request per symbol still without an accepted response, in universe order, at most
           25 per New York calendar day, inside the spec's fixed acquisition window (the first
           fetch day and the 6 calendar days after it); it refuses to run after the window. The
           first accepted response for a symbol is stored as raw bytes with its SHA-256 and fetch
           time and is never fetched again or replaced. A rate-limit or information message
           stops the run; nothing is stored.
``report`` writes the earnings validation report (hashes, fetch times, row counts and every
           exclusion that needs no price), committed before any return is computed.

The key comes from ``AppSettings`` (``ALPHAVANTAGE_API_KEY``), is used to build one URL at a time
and is never stored, logged or printed. Requests go through ``earnings_sources.urllib_get``, which
allows only the fixed vendor URL and refuses redirects. Nothing here reads prices or trades.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import yaml

from semiedge.data.calendar import TradingCalendar
from semiedge.data.earnings_sources import HttpGet, urllib_get

URL = "https://www.alphavantage.co/query"
ROOT = Path(__file__).resolve().parents[3]
UNIVERSE = ROOT / "config/h6/universe.yaml"
REPORT = ROOT / "docs/research/evidence/pead-earnings-validation.md"
MANIFEST = "manifest.json"
ACQUISITION = "acquisition.json"  # first fetch day and requests per day
WINDOW_DAYS = 7  # the first fetch day and the 6 calendar days after it
MAX_PER_DAY = 25
TEST_START, TEST_END = date(2023, 1, 3), date(2026, 11, 27)
CANDIDATE_FROM = date(2022, 12, 1)
MAX_UNAVAILABLE = 6
PAUSE_SECONDS = 15.0  # stay well under the free tier's per-minute limit
_MESSAGE_KEYS = ("Information", "Note", "Error Message")


def u60h() -> tuple[str, ...]:
    raw = yaml.safe_load(UNIVERSE.read_text(encoding="utf-8"))
    return tuple(m["symbol"] for m in raw["members"] if m.get("group") == "u60h")


# ------------------------------------------------------------------ acceptance


def accept(body: bytes, symbol: str) -> tuple[bool, str]:
    """``(True, "ok")`` for an accepted response, else ``(False, reason)`` (spec: Data)."""
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False, "malformed_json"
    if not isinstance(doc, dict):
        return False, "malformed_json"
    if any(k in doc for k in _MESSAGE_KEYS):
        return False, "vendor_message"
    if doc.get("symbol") != symbol:
        return False, "wrong_symbol"
    if not isinstance(doc.get("quarterlyEarnings"), list):
        return False, "no_quarterly_list"
    return True, "ok"


@dataclass(frozen=True)
class FetchResult:
    accepted: tuple[str, ...]
    failed: dict[str, str]
    stopped: str | None  # why the run stopped early, if it did


def _write_atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_manifest(out: Path) -> dict[str, dict[str, str]]:
    path = out / MANIFEST
    if not path.exists():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise ValueError("manifest is malformed")
    return doc


class AcquisitionClosedError(RuntimeError):
    """The spec's acquisition window has closed; no further request may be sent."""


def ny_day(moment: datetime) -> date:
    return moment.astimezone(ZoneInfo("America/New_York")).date()


def load_acquisition(out: Path) -> dict[str, Any]:
    path = out / ACQUISITION
    if not path.exists():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or not isinstance(doc.get("requests", {}), dict):
        raise ValueError("acquisition record is malformed")
    return doc


def window_end(acq: dict[str, Any]) -> date | None:
    first = acq.get("first_day")
    return None if first is None else date.fromisoformat(first) + timedelta(days=WINDOW_DAYS - 1)


def acquisition_ended(out: Path, symbols: Iterable[str], today: date) -> bool:
    """Every symbol accepted, or the window has closed (spec: Acquisition schedule)."""
    manifest = load_manifest(out)
    if all(s in manifest for s in symbols):
        return True
    end = window_end(load_acquisition(out))
    return end is not None and today > end


def fetch(
    symbols: Iterable[str],
    out: Path,
    key: str,
    *,
    http_get: HttpGet = urllib_get,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> FetchResult:
    """Request each symbol without an accepted response, in order; store the first accepted one.

    At most ``MAX_PER_DAY`` requests per New York calendar day, and none after the window.
    """
    out.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(out)
    acq = load_acquisition(out)
    today = ny_day(now()).isoformat()
    end = window_end(acq)
    if end is not None and today > end.isoformat():
        raise AcquisitionClosedError(f"the acquisition window ended on {end}")
    acq.setdefault("first_day", today)
    acq.setdefault("requests", {})
    accepted: list[str] = []
    failed: dict[str, str] = {}
    sent = 0
    for symbol in symbols:
        if symbol in manifest:
            continue  # accepted earlier: never re-fetched or replaced
        if int(acq["requests"].get(today, 0)) >= MAX_PER_DAY:
            return FetchResult(tuple(accepted), failed, "daily_limit")
        if sent:
            sleep(PAUSE_SECONDS)
        sent += 1
        acq["requests"][today] = int(acq["requests"].get(today, 0)) + 1
        _write_atomic(out / ACQUISITION, json.dumps(acq, indent=1, sort_keys=True).encode())
        url = f"{URL}?{urlencode({'function': 'EARNINGS', 'symbol': symbol, 'apikey': key})}"
        try:
            status, body = http_get(url, {}, 30.0)
        except Exception as exc:  # transport error: keep the class name only, never the text
            failed[symbol] = f"transport_{type(exc).__name__.lower()}"
            continue
        finally:
            del url  # contains the key
        if status != 200:
            failed[symbol] = f"http_{int(status)}"
            if status == 429:
                return FetchResult(tuple(accepted), failed, "rate_limited")
            continue
        ok, reason = accept(body, symbol)
        if not ok:
            failed[symbol] = reason
            if reason == "vendor_message":  # the free tier's daily limit answers this way
                return FetchResult(tuple(accepted), failed, "vendor_message")
            continue
        path = out / f"{symbol}.json"
        if path.exists():
            raise FileExistsError(f"{path} exists but is not in the manifest; refusing to replace")
        _write_atomic(path, body)
        manifest[symbol] = {"sha256": hashlib.sha256(body).hexdigest(),
                            "fetched_at": now().isoformat(timespec="seconds")}  # fmt: skip
        _write_atomic(out / MANIFEST, json.dumps(manifest, indent=1, sort_keys=True).encode())
        accepted.append(symbol)
    return FetchResult(tuple(accepted), failed, None)


# ------------------------------------------------------------------ rows and exclusions


def finite(value: Any) -> float | None:
    """A finite number from a vendor field, else None ("None", "", NaN and infinity included)."""
    if isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


@dataclass(frozen=True)
class Row:
    symbol: str
    fiscal: str
    reported: date
    time: str | None
    surprise: float | None  # reportedEPS - estimatedEPS when both are finite


def parse_rows(symbol: str, body: bytes) -> tuple[list[Row], int]:
    """Rows of an accepted response, and the number of malformed rows left out."""
    doc = json.loads(body.decode("utf-8"))
    rows, malformed = [], 0
    for raw in doc["quarterlyEarnings"]:
        if not isinstance(raw, dict):
            malformed += 1
            continue
        fiscal = raw.get("fiscalDateEnding")
        try:
            reported = date.fromisoformat(str(raw.get("reportedDate")))
        except ValueError:
            malformed += 1
            continue
        if not isinstance(fiscal, str) or not fiscal:
            malformed += 1
            continue
        rep, est = finite(raw.get("reportedEPS")), finite(raw.get("estimatedEPS"))
        t = raw.get("reportTime")
        rows.append(Row(symbol, fiscal, reported, t if isinstance(t, str) else None,
                        rep - est if rep is not None and est is not None else None))  # fmt: skip
    return rows, malformed


def reaction_session(row: Row, cal: TradingCalendar) -> date | None:
    """Spec: pre-market -> reportedDate (or the next session); post-market -> next session."""
    if row.time == "pre-market":
        return row.reported if cal.is_session(row.reported) else cal.next_session(row.reported)
    if row.time == "post-market":
        return cal.next_session(row.reported)
    return None


@dataclass(frozen=True)
class Event:
    symbol: str
    fiscal: str
    reported: date
    a: date
    surprise: float


def events(
    rows: list[Row], cal: TradingCalendar, counts: dict[str, int] | None = None
) -> list[Event]:
    """Test events (a in the test window) after time, duplicate and surprise exclusions.

    Order (spec): candidates from 2022-12-01, ``no_time``, then duplicates (every row of a
    repeated fiscal quarter, then every row of a repeated reaction session), then the test
    window, then ``no_surprise``.
    """
    c = counts if counts is not None else {}
    for k in ("candidates", "no_time", "dup_fiscal", "dup_session", "outside_window",
              "no_surprise", "events"):  # fmt: skip
        c.setdefault(k, 0)
    cand = [r for r in rows if r.reported >= CANDIDATE_FROM]
    c["candidates"] += len(cand)
    timed = []
    for r in cand:
        a = reaction_session(r, cal)
        if a is None:
            c["no_time"] += 1
        else:
            timed.append((r, a))
    by_fiscal: dict[tuple[str, str], int] = {}
    for r, _ in timed:
        by_fiscal[(r.symbol, r.fiscal)] = by_fiscal.get((r.symbol, r.fiscal), 0) + 1
    kept = [(r, a) for r, a in timed if by_fiscal[(r.symbol, r.fiscal)] == 1]
    c["dup_fiscal"] += len(timed) - len(kept)
    by_a: dict[tuple[str, date], int] = {}
    for r, a in kept:
        by_a[(r.symbol, a)] = by_a.get((r.symbol, a), 0) + 1
    unique = [(r, a) for r, a in kept if by_a[(r.symbol, a)] == 1]
    c["dup_session"] += len(kept) - len(unique)
    out = []
    for r, a in unique:
        if not TEST_START <= a <= TEST_END:
            c["outside_window"] += 1
        elif r.surprise is None:
            c["no_surprise"] += 1
        else:
            out.append(Event(r.symbol, r.fiscal, r.reported, a, r.surprise))
    c["events"] += len(out)
    return out


# ------------------------------------------------------------------ report


def report(out: Path, symbols: tuple[str, ...], command: str, today: date) -> str:
    manifest = load_manifest(out)
    cal = TradingCalendar("XNYS")
    lines = [
        "# pead_v1 earnings validation (no prices read)",
        "",
        f"Command: `{command}`. Test window {TEST_START}..{TEST_END}; candidates from "
        f"{CANDIDATE_FROM}.",
        "",
        "| Symbol | Rows | Malformed | Candidates | no_time | dup_fiscal | dup_session "
        "| Outside window | no_surprise | Events | Fetched (UTC) | SHA-256 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    total: dict[str, int] = {}
    unavailable = []
    for s in symbols:
        if s not in manifest:
            unavailable.append(s)
            continue
        body = (out / f"{s}.json").read_bytes()
        if hashlib.sha256(body).hexdigest() != manifest[s]["sha256"]:
            raise ValueError(f"{s}: stored response differs from its manifest hash")
        rows, malformed = parse_rows(s, body)
        c: dict[str, int] = {}
        events(rows, cal, c)
        for k, v in c.items():
            total[k] = total.get(k, 0) + v
        total["rows"] = total.get("rows", 0) + len(rows)
        total["malformed"] = total.get("malformed", 0) + malformed
        lines.append(
            f"| {s} | {len(rows)} | {malformed} | {c['candidates']} | {c['no_time']} | "
            f"{c['dup_fiscal']} | {c['dup_session']} | {c['outside_window']} | "
            f"{c['no_surprise']} | {c['events']} | {manifest[s]['fetched_at']} | "
            f"`{manifest[s]['sha256']}` |"
        )
    acq = load_acquisition(out)
    ended = acquisition_ended(out, symbols, today)
    may_run = ended and len(unavailable) <= MAX_UNAVAILABLE
    lines += [
        "",
        f"Totals: {json.dumps(total, sort_keys=True)}",
        "",
        f"Acquisition: first day {acq.get('first_day')}, window end {window_end(acq)}, "
        f"requests per day {json.dumps(acq.get('requests', {}), sort_keys=True)}; "
        f"ended: {'yes' if ended else 'no'}.",
        f"Source-unavailable symbols ({len(unavailable)}): {', '.join(unavailable) or 'none'}",
        f"Test may run: {'yes' if may_run else 'no'} (acquisition ended and at most "
        f"{MAX_UNAVAILABLE} unavailable).",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("report")
    r.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    symbols = u60h()
    if args.cmd == "fetch":
        from semiedge.config.settings import AppSettings  # noqa: PLC0415

        secret = AppSettings().alphavantage_api_key
        if secret is None:
            raise SystemExit("ALPHAVANTAGE_API_KEY is not configured")
        res = fetch(symbols, args.out, secret.get_secret_value())
        left = [s for s in symbols if s not in load_manifest(args.out)]
        summary = {"accepted": res.accepted, "failed": res.failed, "stopped": res.stopped,
                   "still_needed": len(left)}  # fmt: skip
        sys.stdout.write(json.dumps(summary) + "\n")
        return
    command = "python -m semiedge.research.earnings_history " + " ".join(sys.argv[1:])
    REPORT.write_text(
        report(args.out, symbols, command, ny_day(datetime.now(UTC))),
        encoding="utf-8",
        newline="\n",
    )
    sys.stdout.write(f"wrote {REPORT}; commit it before any return is computed\n")


if __name__ == "__main__":
    main()
