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


class _DuplicateKeyError(ValueError):
    pass


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise _DuplicateKeyError("duplicate JSON field")
    return dict(pairs)


def strict_json(body: bytes) -> Any:
    """Decode JSON, refusing duplicate object fields (they could hide a value, F-1091)."""
    return json.loads(body.decode("utf-8"), object_pairs_hook=_no_duplicates)


def accept(body: bytes, symbol: str) -> tuple[bool, str]:
    """``(True, "ok")`` for an accepted response, else ``(False, reason)`` (spec: Data).

    A response with a duplicated JSON field is malformed (F-1091).
    """
    try:
        doc = strict_json(body)
    except (UnicodeDecodeError, ValueError):  # JSONDecodeError and duplicates are ValueErrors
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


def _iso_day(value: Any, what: str) -> date:
    """A canonical ``YYYY-MM-DD`` date; other spellings fail closed (F-1088)."""
    if not isinstance(value, str):
        raise ValueError(f"acquisition record: {what} is not a date")
    try:
        d = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"acquisition record: {what} is not a date") from None
    if d.isoformat() != value:
        raise ValueError(f"acquisition record: {what} is not a canonical date")
    return d


def load_acquisition(out: Path) -> dict[str, Any]:
    """The acquisition record, validated; any inconsistency fails closed (F-1082)."""
    path = out / ACQUISITION
    if not path.exists():
        return {}
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or set(doc) != {"first_day", "requests", "runs"}:
        raise ValueError("acquisition record is malformed")
    first = _iso_day(doc["first_day"], "first_day")
    last = first + timedelta(days=WINDOW_DAYS - 1)
    requests, runs = doc["requests"], doc["runs"]
    if not isinstance(requests, dict) or not isinstance(runs, list):
        raise ValueError("acquisition record is malformed")
    for day, n in requests.items():
        d = _iso_day(day, "a request day")
        if not first <= d <= last or type(n) is not int or not 0 <= n <= MAX_PER_DAY:
            raise ValueError("acquisition record has an impossible request count")
    for day in runs:
        d = _iso_day(day, "a run day")
        if not first <= d <= last:
            raise ValueError("acquisition record has a run outside the window")
    if len(set(runs)) != len(runs) or set(requests) - set(runs):
        raise ValueError("acquisition record is inconsistent")
    return doc


def window_end(acq: dict[str, Any]) -> date | None:
    first = acq.get("first_day")
    return None if first is None else date.fromisoformat(first) + timedelta(days=WINDOW_DAYS - 1)


def acquisition_ended(out: Path, symbols: Iterable[str], today: date) -> bool:
    """Every symbol accepted, or the window has closed (spec: Acquisition schedule).

    Without a valid acquisition record there is no schedule evidence, so never (F-1092).
    """
    acq = load_acquisition(out)
    if not acq:
        return False
    manifest = load_manifest(out)
    if all(s in manifest for s in symbols):
        return True
    end = window_end(acq)
    return end is not None and today > end


class AcquisitionRefusedError(RuntimeError):
    """Today's run already happened, or the stored state needs attention first."""


def _adopt_orphans(out: Path, symbols: tuple[str, ...], manifest: dict[str, Any]) -> list[str]:
    """F-1085: a response stored before a crash, with no manifest entry, is the first accepted
    response. It is adopted (never re-fetched) if it is still acceptable, else refused."""
    adopted = []
    for s in symbols:
        path = out / f"{s}.json"
        if s in manifest or not path.exists():
            continue
        body = path.read_bytes()
        if accept(body, s) != (True, "ok"):
            raise AcquisitionRefusedError(f"{path} is not in the manifest and is not acceptable")
        stamp = datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(timespec="seconds")
        manifest[s] = {"sha256": hashlib.sha256(body).hexdigest(), "fetched_at": stamp,
                       "recovered": "adopted after an interrupted run"}  # fmt: skip
        adopted.append(s)
    if adopted:
        _write_atomic(out / MANIFEST, json.dumps(manifest, indent=1, sort_keys=True).encode())
    return adopted


def _request(symbol: str, key: str, http_get: HttpGet) -> tuple[bytes | None, str, str | None]:
    """One request: ``(accepted body, "ok", None)`` or ``(None, reason, stop-the-run reason)``."""
    url = f"{URL}?{urlencode({'function': 'EARNINGS', 'symbol': symbol, 'apikey': key})}"
    try:
        status, body = http_get(url, {}, 30.0)
    except Exception as exc:  # transport error: keep the class name only, never the text
        return None, f"transport_{type(exc).__name__.lower()}", None
    finally:
        del url  # contains the key
    if status != 200:
        return None, f"http_{int(status)}", "rate_limited" if status == 429 else None
    ok, reason = accept(body, symbol)
    if reason == "vendor_message":  # the daily limit answers this way: stop, store nothing (F-1090)
        return None, reason, "vendor_message"
    if contains_secret(body, key):  # F-1084, F-1087: never persist an echoed key, however encoded
        return None, "secret_in_response", None
    if not ok:
        return None, reason, None
    return body, "ok", None


def contains_secret(body: bytes, key: str) -> bool:
    """The key in the raw bytes, or in any decoded JSON string or object key (escapes resolved)."""
    if not key:
        return False
    if key.encode("utf-8") in body:
        return True
    try:  # every decoded pair is kept, duplicates included (F-1091)
        doc = json.loads(body.decode("utf-8"), object_pairs_hook=lambda pairs: pairs)
    except (UnicodeDecodeError, ValueError):
        return False
    stack: list[Any] = [doc]
    while stack:
        x = stack.pop()
        if isinstance(x, str) and key in x:
            return True
        elif isinstance(x, list | tuple):  # objects decode as lists of (key, value) pairs
            stack.extend(x)
    return False


def _start_run(
    out: Path, syms: tuple[str, ...], manifest: dict[str, Any], run_day: str
) -> tuple[dict[str, Any], str]:
    """Validate the window and record today's run before any request; refuse otherwise."""
    acq = load_acquisition(out)
    if not acq:
        # F-1089: a new window starts only on an empty store, never after earlier acquisition
        if manifest or any((out / f"{s}.json").exists() for s in syms):
            raise AcquisitionRefusedError("responses exist but the acquisition record is missing")
        acq = {"first_day": run_day, "requests": {}, "runs": []}
    end = window_end(acq)
    assert end is not None  # noqa: S101 - first_day is always set here
    if run_day > end.isoformat():
        raise AcquisitionClosedError(f"the acquisition window ended on {end}")
    if run_day < acq["first_day"]:  # F-1088: never before the window either
        raise AcquisitionRefusedError("today is before the acquisition window's first day")
    if run_day in acq["runs"]:
        raise AcquisitionRefusedError(f"today's acquisition run ({run_day}) already happened")
    acq["runs"].append(run_day)
    _write_atomic(out / ACQUISITION, json.dumps(acq, indent=1, sort_keys=True).encode())
    return acq, run_day


def fetch(
    symbols: Iterable[str],
    out: Path,
    key: str,
    *,
    http_get: HttpGet = urllib_get,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> FetchResult:
    """One acquisition run: request each symbol without an accepted response, in order, and
    store the first accepted response.

    At most one run per New York calendar day (F-1083), at most ``MAX_PER_DAY`` requests that
    day, none outside the window; the date, window and cap are checked again before every
    request, and a run that reaches the next day stops there (F-1081).
    """
    syms = tuple(symbols)
    out.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(out)
    _adopt_orphans(out, syms, manifest)
    acq, run_day = _start_run(out, syms, manifest, ny_day(now()).isoformat())
    accepted: list[str] = []
    failed: dict[str, str] = {}
    sent = 0
    for symbol in syms:
        if symbol in manifest:
            continue  # accepted earlier: never re-fetched or replaced
        if sent:
            sleep(PAUSE_SECONDS)
        if ny_day(now()).isoformat() != run_day:
            return FetchResult(tuple(accepted), failed, "day_changed")
        if int(acq["requests"].get(run_day, 0)) >= MAX_PER_DAY:
            return FetchResult(tuple(accepted), failed, "daily_limit")
        sent += 1
        acq["requests"][run_day] = int(acq["requests"].get(run_day, 0)) + 1
        _write_atomic(out / ACQUISITION, json.dumps(acq, indent=1, sort_keys=True).encode())
        body, reason, stop = _request(symbol, key, http_get)
        if body is None:
            failed[symbol] = reason
            if stop is not None:
                return FetchResult(tuple(accepted), failed, stop)
            continue
        path = out / f"{symbol}.json"
        if path.exists():  # pragma: no cover - orphans are adopted before any request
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
    except (TypeError, ValueError, OverflowError):  # F-1086: 10**400 is valid JSON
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
