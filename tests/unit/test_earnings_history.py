"""pead_v1 earnings-history fetch and exclusions, with a fake transport only (no network)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from semiedge.data.calendar import TradingCalendar
from semiedge.research import earnings_history as eh

CAL = TradingCalendar("XNYS")
KEY = "SECRET-KEY-123"


def _body(symbol: str, rows: list[dict[str, object]] | None = None) -> bytes:
    return json.dumps({"symbol": symbol, "quarterlyEarnings": rows or []}).encode()


def _row(reported: str, time: str | None = "post-market", rep: object = "1.10",
         est: object = "1.00", fiscal: str | None = None) -> dict[str, object]:  # fmt: skip
    out: dict[str, object] = {"fiscalDateEnding": fiscal or f"F{reported}",
                              "reportedDate": reported, "reportedEPS": rep,
                              "estimatedEPS": est}  # fmt: skip
    if time is not None:
        out["reportTime"] = time
    return out


class FakeGet:
    def __init__(self, answers: dict[str, tuple[int, bytes]]) -> None:
        self.answers = answers
        self.urls: list[str] = []

    def __call__(self, url: str, headers: object, timeout: float) -> tuple[int, bytes]:
        self.urls.append(url)
        sym = url.split("symbol=")[1].split("&", maxsplit=1)[0]
        return self.answers[sym]


DAY1 = datetime(2026, 12, 1, 15, tzinfo=UTC)  # 10:00 New York


def _fetch(tmp: Path, get: FakeGet, symbols: tuple[str, ...],
           at: datetime = DAY1) -> eh.FetchResult:  # fmt: skip
    return eh.fetch(symbols, tmp, KEY, http_get=get, sleep=lambda _: None, now=lambda: at)


def test_accept_rules() -> None:
    assert eh.accept(_body("MMM"), "MMM") == (True, "ok")  # an empty history is valid
    assert eh.accept(b"{not json", "MMM") == (False, "malformed_json")
    assert eh.accept(b"[]", "MMM") == (False, "malformed_json")
    assert eh.accept(json.dumps({"Information": "limit"}).encode(), "MMM")[1] == "vendor_message"
    assert eh.accept(_body("EMR"), "MMM") == (False, "wrong_symbol")
    assert eh.accept(json.dumps({"symbol": "MMM"}).encode(), "MMM") == (False, "no_quarterly_list")


NEXT = DAY1 + timedelta(days=1)


def test_first_accepted_response_is_stored_once_and_never_replaced(tmp_path: Path) -> None:
    get = FakeGet({"MMM": (200, _body("MMM", [_row("2024-01-23")])), "EMR": (500, b"")})
    res = _fetch(tmp_path, get, ("MMM", "EMR"))
    assert res.accepted == ("MMM",)
    assert res.failed == {"EMR": "http_500"}
    manifest = eh.load_manifest(tmp_path)
    first = (tmp_path / "MMM.json").read_bytes()
    assert manifest["MMM"]["fetched_at"] == "2026-12-01T15:00:00+00:00"
    # the next day's run asks only for what is still missing; MMM's file is unchanged
    get.answers["MMM"] = (200, _body("MMM", [_row("2025-01-01")]))
    get.answers["EMR"] = (200, _body("EMR"))
    get.urls.clear()
    res2 = _fetch(tmp_path, get, ("MMM", "EMR"), at=NEXT)
    assert res2.accepted == ("EMR",)
    assert all("symbol=MMM" not in u for u in get.urls)
    assert (tmp_path / "MMM.json").read_bytes() == first


def test_vendor_message_and_429_stop_the_run_without_storing(tmp_path: Path) -> None:
    limit = json.dumps({"Information": "daily limit"}).encode()
    get = FakeGet({"MMM": (200, limit), "EMR": (200, _body("EMR"))})
    res = _fetch(tmp_path, get, ("MMM", "EMR"))
    assert (res.stopped, res.accepted) == ("vendor_message", ())
    assert not (tmp_path / "MMM.json").exists()
    get2 = FakeGet({"MMM": (429, b""), "EMR": (200, _body("EMR"))})
    assert _fetch(tmp_path, get2, ("MMM", "EMR"), at=NEXT).stopped == "rate_limited"
    assert len(get2.urls) == 1


def test_one_run_per_day_and_the_daily_cap(tmp_path: Path) -> None:
    """F-1083: a second run the same New York day is refused, even after a stop."""
    syms = tuple(f"S{i}" for i in range(30))
    get = FakeGet(dict.fromkeys(syms, (500, b"")))  # every request fails, so all are retried
    res = _fetch(tmp_path, get, syms)
    assert (len(get.urls), res.stopped) == (25, "daily_limit")
    with pytest.raises(eh.AcquisitionRefusedError, match="already happened"):
        _fetch(tmp_path, get, syms)
    rl = FakeGet(dict.fromkeys(syms, (429, b"")))
    _fetch(tmp_path, rl, syms, at=NEXT)
    with pytest.raises(eh.AcquisitionRefusedError):
        _fetch(tmp_path, rl, syms, at=NEXT + timedelta(hours=3))  # retry after a stop: refused
    assert len(rl.urls) == 1
    _fetch(tmp_path, get, syms, at=NEXT + timedelta(days=1))
    assert len(get.urls) == 50
    assert all("function=EARNINGS" in u and u.startswith(eh.URL + "?") for u in get.urls)
    for f in tmp_path.iterdir():
        assert KEY not in f.read_text(encoding="utf-8")
    assert KEY not in repr(res)


def _clock(before: datetime, after: datetime, n: int) -> object:
    """Answers ``before`` for the first ``n`` reads of the time (the run's setup and its first
    request), then ``after``."""
    times = iter([before] * n + [after] * 20)
    return lambda: next(times)


def test_a_run_that_reaches_the_next_day_stops_there(tmp_path: Path) -> None:
    """F-1081: the date, window and cap are checked again before every request."""
    get = FakeGet(dict.fromkeys(("MMM", "EMR", "ETN"), (500, b"")))
    clock = _clock(datetime(2026, 12, 2, 4, 59, 50, tzinfo=UTC),  # 23:59:50 New York, Dec 1
                   datetime(2026, 12, 2, 5, 0, 10, tzinfo=UTC), 2)  # fmt: skip
    res = eh.fetch(("MMM", "EMR", "ETN"), tmp_path, KEY, http_get=get, sleep=lambda _: None,
                   now=clock)  # type: ignore[arg-type]  # fmt: skip
    assert res.stopped == "day_changed"
    assert len(get.urls) == 1
    assert eh.load_acquisition(tmp_path)["requests"] == {"2026-12-01": 1}
    # on the window's last day, a run reaching midnight sends nothing after the window
    last = tmp_path / "late"
    last.mkdir()
    acq = {"first_day": "2026-12-01", "requests": {}, "runs": []}
    (last / eh.ACQUISITION).write_text(json.dumps(acq), encoding="utf-8")
    get2 = FakeGet(dict.fromkeys(("MMM", "EMR"), (500, b"")))
    clock2 = _clock(datetime(2026, 12, 8, 4, 59, 50, tzinfo=UTC),
                    datetime(2026, 12, 8, 5, 0, 10, tzinfo=UTC), 2)  # fmt: skip
    res2 = eh.fetch(("MMM", "EMR"), last, KEY, http_get=get2, sleep=lambda _: None,
                    now=clock2)  # type: ignore[arg-type]  # fmt: skip
    assert (res2.stopped, len(get2.urls)) == ("day_changed", 1)


@pytest.mark.parametrize(
    "record",
    [
        {"requests": {"2026-12-01": 3}, "runs": ["2026-12-01"]},  # no first_day
        {"first_day": "2026-12-01", "requests": {"2026-12-01": -5}, "runs": ["2026-12-01"]},
        {"first_day": "2026-12-01", "requests": {"2026-12-01": 26}, "runs": ["2026-12-01"]},
        {"first_day": "2026-12-01", "requests": {"2026-12-09": 1}, "runs": ["2026-12-09"]},
        {"first_day": "2026-12-01", "requests": {"2026-12-01": 1}, "runs": []},
        {"first_day": "not-a-date", "requests": {}, "runs": []},
        {"first_day": "2026-12-01", "requests": {"2026-12-01": 1.5}, "runs": ["2026-12-01"]},
        {"first_day": "2026-12-01", "requests": {}, "runs": ["2026-12-01", "2026-12-01"]},
        {"first_day": "2026-12-01", "requests": {"20261201": 25}, "runs": ["20261201"]},
        {"first_day": "20261201", "requests": {}, "runs": []},
    ],
)
def test_a_bad_acquisition_record_fails_closed(tmp_path: Path, record: dict[str, object]) -> None:
    """F-1082: nothing is sent when the stored record is inconsistent."""
    (tmp_path / eh.ACQUISITION).write_text(json.dumps(record), encoding="utf-8")
    get = FakeGet({"MMM": (200, _body("MMM"))})
    with pytest.raises(ValueError, match="acquisition record"):
        _fetch(tmp_path, get, ("MMM",), at=datetime(2026, 12, 3, 15, tzinfo=UTC))
    assert get.urls == []


def test_the_window_is_seven_new_york_days_and_then_closed(tmp_path: Path) -> None:
    get = FakeGet({"MMM": (500, b""), "EMR": (200, _body("EMR"))})
    _fetch(tmp_path, get, ("MMM", "EMR"))
    assert eh.load_acquisition(tmp_path)["first_day"] == "2026-12-01"
    late = datetime(2026, 12, 8, 4, 30, tzinfo=UTC)  # 23:30 New York on Dec 7: the last day
    _fetch(tmp_path, get, ("MMM", "EMR"), at=late)
    with pytest.raises(eh.AcquisitionClosedError, match="2026-12-07"):
        _fetch(tmp_path, get, ("MMM", "EMR"), at=datetime(2026, 12, 8, 15, tzinfo=UTC))
    assert not eh.acquisition_ended(tmp_path, ("MMM", "EMR"), date(2026, 12, 7))
    assert eh.acquisition_ended(tmp_path, ("MMM", "EMR"), date(2026, 12, 8))
    assert eh.acquisition_ended(tmp_path, ("EMR",), date(2026, 12, 2))  # all accepted


def test_transport_error_keeps_only_the_class_name(tmp_path: Path) -> None:
    def boom(url: str, headers: object, timeout: float) -> tuple[int, bytes]:
        raise ConnectionError(f"failed {url}")

    res = eh.fetch(("MMM",), tmp_path, KEY, http_get=boom, sleep=lambda _: None, now=lambda: DAY1)
    assert res.failed == {"MMM": "transport_connectionerror"}
    assert KEY not in repr(res)


def test_a_response_echoing_the_key_is_never_stored(tmp_path: Path) -> None:
    """F-1084: an otherwise acceptable response that contains the key is refused."""
    echo = json.dumps({"symbol": "MMM", "quarterlyEarnings": [], "debug": KEY}).encode()
    res = _fetch(tmp_path, FakeGet({"MMM": (200, echo)}), ("MMM",))
    assert res.failed == {"MMM": "secret_in_response"}
    assert not (tmp_path / "MMM.json").exists()
    assert all(KEY not in f.read_text(encoding="utf-8") for f in tmp_path.iterdir())


def test_an_orphan_response_is_adopted_without_a_new_request(tmp_path: Path) -> None:
    """F-1085: a response stored before a crash (no manifest entry) is the first accepted one."""
    first = _body("MMM", [_row("2024-01-23")])
    (tmp_path / "MMM.json").write_bytes(first)
    acq = {"first_day": "2026-12-01", "requests": {}, "runs": []}
    (tmp_path / eh.ACQUISITION).write_text(json.dumps(acq), encoding="utf-8")
    get = FakeGet({"MMM": (200, _body("MMM")), "EMR": (200, _body("EMR"))})
    _fetch(tmp_path, get, ("MMM", "EMR"))
    assert all("symbol=MMM" not in u for u in get.urls)
    assert (tmp_path / "MMM.json").read_bytes() == first
    assert "recovered" in eh.load_manifest(tmp_path)["MMM"]
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "MMM.json").write_bytes(b"old")
    (bad / eh.ACQUISITION).write_text(json.dumps(acq), encoding="utf-8")
    get2 = FakeGet({"MMM": (200, _body("MMM"))})
    with pytest.raises(eh.AcquisitionRefusedError, match="not acceptable"):
        _fetch(bad, get2, ("MMM",))
    assert (bad / "MMM.json").read_bytes() == b"old"
    assert get2.urls == []


def test_an_encoded_key_echo_is_refused(tmp_path: Path) -> None:
    """F-1087: a JSON escape such as \\u0053 cannot hide the key from the check."""
    escaped = f"\\u{ord(KEY[0]):04x}" + KEY[1:]
    body = ('{"symbol": "MMM", "quarterlyEarnings": [], "note": "' + escaped + '"}').encode()
    assert KEY.encode() not in body
    assert eh.contains_secret(body, KEY)
    res = _fetch(tmp_path, FakeGet({"MMM": (200, body)}), ("MMM",))
    assert res.failed == {"MMM": "secret_in_response"}
    assert not (tmp_path / "MMM.json").exists()
    as_key = json.dumps({"symbol": "MMM", "quarterlyEarnings": [], KEY: 1}).encode()
    assert eh.contains_secret(as_key, KEY)


def test_a_vendor_message_echoing_the_key_still_stops_the_run(tmp_path: Path) -> None:
    """F-1090: the stop condition survives; nothing is stored."""
    msg = json.dumps({"Information": f"limit for key {KEY}"}).encode()
    get = FakeGet({"MMM": (200, msg), "EMR": (200, _body("EMR"))})
    res = _fetch(tmp_path, get, ("MMM", "EMR"))
    assert (res.stopped, len(get.urls)) == ("vendor_message", 1)
    assert not (tmp_path / "MMM.json").exists()


def test_no_new_window_over_earlier_acquisition(tmp_path: Path) -> None:
    """F-1089: responses without an acquisition record fail closed, sending nothing."""
    get = FakeGet({"MMM": (200, _body("MMM")), "EMR": (200, _body("EMR"))})
    _fetch(tmp_path, get, ("MMM", "EMR"))
    (tmp_path / eh.ACQUISITION).unlink()
    get.urls.clear()
    with pytest.raises(eh.AcquisitionRefusedError, match="record is missing"):
        _fetch(tmp_path, get, ("MMM", "EMR", "ETN"), at=NEXT)
    assert get.urls == []


def test_no_request_before_the_window(tmp_path: Path) -> None:
    """F-1088: a first day in the future refuses the run."""
    acq = {"first_day": "2026-12-05", "requests": {}, "runs": []}
    (tmp_path / eh.ACQUISITION).write_text(json.dumps(acq), encoding="utf-8")
    get = FakeGet({"MMM": (200, _body("MMM"))})
    with pytest.raises(eh.AcquisitionRefusedError, match="before the acquisition window"):
        _fetch(tmp_path, get, ("MMM",))
    assert get.urls == []


def test_a_duplicate_field_cannot_hide_an_encoded_key(tmp_path: Path) -> None:
    """F-1091: a duplicated field is malformed, and every decoded pair is checked."""
    escaped = f"\\u{ord(KEY[0]):04x}" + KEY[1:]
    body = ('{"symbol": "MMM", "quarterlyEarnings": [], "debug": "' + escaped
            + '", "debug": "safe"}').encode()  # fmt: skip
    assert KEY.encode() not in body
    assert eh.contains_secret(body, KEY)
    assert eh.accept(b'{"symbol": "MMM", "quarterlyEarnings": [], "a": 1, "a": 2}', "MMM") == (
        False, "malformed_json")  # fmt: skip
    res = _fetch(tmp_path, FakeGet({"MMM": (200, body)}), ("MMM",))
    assert res.failed == {"MMM": "secret_in_response"}
    assert not (tmp_path / "MMM.json").exists()


def test_the_report_never_approves_without_the_acquisition_record(tmp_path: Path) -> None:
    """F-1092: full coverage but no schedule record: the test may not run."""
    _fetch(tmp_path, FakeGet({"MMM": (200, _body("MMM"))}), ("MMM",))
    assert "Test may run: yes" in eh.report(tmp_path, ("MMM",), "cmd", date(2026, 12, 2))
    (tmp_path / eh.ACQUISITION).unlink()
    assert not eh.acquisition_ended(tmp_path, ("MMM",), date(2026, 12, 9))
    assert "Test may run: no" in eh.report(tmp_path, ("MMM",), "cmd", date(2026, 12, 9))


def test_finite_eps_only() -> None:
    assert eh.finite("1.5") == 1.5
    for bad in ("None", "", None, "nan", "inf", "-Infinity", True, "abc", 10**400):
        assert eh.finite(bad) is None, bad


def test_reaction_session_mapping() -> None:
    def a(reported: str, time: str | None) -> date | None:
        return eh.reaction_session(eh.Row("X", "f", date.fromisoformat(reported), time, 1.0), CAL)

    assert a("2024-01-23", "pre-market") == date(2024, 1, 23)  # a Tuesday session
    assert a("2024-01-23", "post-market") == date(2024, 1, 24)
    assert a("2024-01-26", "post-market") == date(2024, 1, 29)  # Friday -> Monday
    assert a("2024-01-27", "pre-market") == date(2024, 1, 29)  # Saturday -> next session
    assert a("2024-07-03", "post-market") == date(2024, 7, 5)  # over the July 4 holiday
    assert a("2024-01-23", None) is None
    assert a("2024-01-23", "during-market") is None


def test_exclusion_order_and_duplicates_remove_every_colliding_row() -> None:
    body = _body("MMM", [
        _row("2022-11-01"),                                       # before candidates
        _row("2023-02-01", time=None),                            # no_time
        _row("2023-05-01", fiscal="Q1"), _row("2023-05-02", fiscal="Q1"),  # dup fiscal: both out
        _row("2023-08-01", time="post-market", fiscal="A"),       # a = 2023-08-02
        _row("2023-08-02", time="pre-market", fiscal="B"),        # a = 2023-08-02: both out
        _row("2022-12-15"),                                       # outside the test window
        _row("2024-02-01", rep="None"),                           # no_surprise
        _row("2024-05-01", rep="1.20", est="1.00"),               # event, surprise 0.2
        {"fiscalDateEnding": "Z", "reportedDate": "not-a-date"},  # malformed
    ])  # fmt: skip
    rows, malformed = eh.parse_rows("MMM", body)
    assert malformed == 1
    c: dict[str, int] = {}
    ev = eh.events(rows, CAL, c)
    assert c == {"candidates": 8, "no_time": 1, "dup_fiscal": 2, "dup_session": 2,
                 "outside_window": 1, "no_surprise": 1, "events": 1}  # fmt: skip
    (e,) = ev
    assert (e.a, round(e.surprise, 9)) == (date(2024, 5, 2), 0.2)


def test_report_checks_hashes_and_lists_unavailable(tmp_path: Path) -> None:
    get = FakeGet({"MMM": (200, _body("MMM", [_row("2024-05-01")])), "EMR": (500, b"")})
    _fetch(tmp_path, get, ("MMM", "EMR"))
    text = eh.report(tmp_path, ("MMM", "EMR"), "cmd", date(2026, 12, 2))
    assert "| MMM | 1 | 0 | 1 |" in text
    assert "Source-unavailable symbols (1): EMR" in text
    assert "Test may run: no" in text  # the window is still open
    assert "Test may run: yes" in eh.report(tmp_path, ("MMM", "EMR"), "cmd", date(2026, 12, 8))
    (tmp_path / "MMM.json").write_bytes(_body("MMM"))
    with pytest.raises(ValueError, match="differs from its manifest hash"):
        eh.report(tmp_path, ("MMM", "EMR"), "cmd", date(2026, 12, 8))


def test_universe_is_the_60_u60h_symbols() -> None:
    syms = eh.u60h()
    assert len(syms) == 60
    assert len(set(syms)) == 60
