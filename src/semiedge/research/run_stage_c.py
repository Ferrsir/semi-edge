"""Run Stage C of the lead-lag plan for the relations that passed Stage B (decision version v2).

``python -m semiedge.research.run_stage_c --data-dir data --stage-b <v2 json> --output <dir>``

For each passing (relation, k, h): rebuild the same signals as Stage B, find events, score their
net returns at the decision cost with the primary, optimistic and delayed fills, and apply gates
C1..C5. Costs use quoted half-spreads when ``--quotes`` is given (fetched per event: the last NBBO
quote at or before the fill time, no older than 2 seconds), else the assumed 5 bps, labelled.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np

from semiedge.data.calendar import TradingCalendar
from semiedge.data.intraday import session_bar_starts
from semiedge.data.schema import Adjustment, DataFeed
from semiedge.research import leadlag_stage_a as sa
from semiedge.research import leadlag_stage_b as sb
from semiedge.research import leadlag_stage_c as sc
from semiedge.research.minute_validation import load_minute_frames
from semiedge.research.run_stage_a import (
    END,
    INDEXES,
    START,
    STOCKS,
    _check_inputs,
    _committed_hashes,
)
from semiedge.research.run_stage_b import DECISION_SHARE, log_opens, relations

MAX_QUOTE_AGE = timedelta(seconds=2)
MAX_SPREAD_OF_MID = 0.01


def quote_half_spread(client: Any, symbol: str, ts: Any) -> float | None:
    """Half-spread in bps of the last acceptable NBBO quote at or before ``ts`` (plan, Stage C)."""
    from alpaca.data.enums import DataFeed as AlpacaFeed  # noqa: PLC0415
    from alpaca.data.requests import StockQuotesRequest  # noqa: PLC0415

    df = client.get_stock_quotes(
        StockQuotesRequest(
            symbol_or_symbols=symbol, start=ts - MAX_QUOTE_AGE, end=ts, feed=AlpacaFeed.SIP
        )
    ).df
    if df.empty:
        return None
    last = df.iloc[-1]
    bid, ask = float(last["bid_price"]), float(last["ask_price"])
    mid = (bid + ask) / 2
    if not (bid > 0 and ask > bid and (ask - bid) <= MAX_SPREAD_OF_MID * mid):
        return None
    return 10_000 * (ask - bid) / 2 / mid


def run(
    data_dir: Path, stage_b: Path, quotes: Callable[[str, Any], float | None] | None
) -> dict[str, Any]:
    report = json.loads(stage_b.read_text(encoding="utf-8"))
    if report.get("complete_share") != DECISION_SHARE:
        raise SystemExit("Stage C reads the decision version (v2) of Stage B")
    wanted = {(t["relation"], t["k"], t["h"]) for t in report["family"] if t.get("passes_stage_b")}
    out: dict[str, Any] = {"stage_b": str(stage_b), "candidates": len(wanted), "results": {}}
    if not wanted:
        return out
    expected = _committed_hashes()
    _check_inputs(data_dir, (*STOCKS, *INDEXES), expected)
    cal = TradingCalendar("XNYS")
    sessions = cal.sessions_in_range(START, END)
    loaded = load_minute_frames(data_dir, (*STOCKS, *INDEXES), feed=DataFeed.SIP,
                                adjustment=Adjustment.SPLIT)  # fmt: skip
    frames = {s: v[0] for s, v in loaded.items()}
    panel = sa.build_panel(frames, (*STOCKS, *INDEXES), sessions, cal)
    opens = log_opens(frames, (*STOCKS, "QQQ"), sessions, cal)
    grids = [session_bar_starts(cal, s, minutes=1) for s in sessions]
    for name, inp, _ in relations(panel, opens, DECISION_SHARE):
        for k, h in {(k, h) for (r, k, h) in wanted if r == name}:
            z_l = sb.standardise(sb.window_sum(inp.e_leader, k))
            z_b = sb.standardise(sb.window_sum(inp.e_follower, k))
            t = np.arange(sa.MINUTES)
            eligible = (t[None, :] >= 5) & (t[None, :] + 3 + h <= inp.minutes_per_day[:, None] - 1)
            events = sc.find_events(z_l, z_b, eligible)
            follower = name.split("->")[1]
            half = None
            if quotes is not None:

                def half(ev: sc.Event, minute: int, sym: str = follower) -> float | None:
                    return quotes(sym, grids[ev.day][minute].to_pydatetime())

            primary = sc.net_returns(events, inp.log_open_b, h, offset=2, half_spread=half)
            delayed = sc.net_returns(events, inp.log_open_b, h, offset=3, half_spread=half)
            optimistic = sc.net_returns(events, inp.log_open_b, h, offset=1, half_spread=half)
            grid = {f"{c:g}bps": sc.gates(
                        sc.net_returns(events, inp.log_open_b, h, fixed=c, half_spread=half),
                        sc.net_returns(events, inp.log_open_b, h, offset=3, fixed=c,
                                       half_spread=half))
                    for c in (2.0, 10.0)}  # fmt: skip
            out["results"][f"{name} k={k} h={h}"] = {
                "long_events": sum(e.sign == 1 for e in events),
                "short_events": sum(e.sign == -1 for e in events),
                "cost": primary["cost"],
                "dropped": primary["dropped"],
                "decision": sc.gates(primary, delayed),
                "optimistic_mean_bps": float(optimistic["net"].mean())
                if len(optimistic["net"])
                else None,
                "cost_grid": grid,
            }
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", type=Path, required=True)
    p.add_argument("--stage-b", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--quotes", action="store_true", help="fetch NBBO quotes per event")
    args = p.parse_args()
    if args.output.exists():
        raise SystemExit("output directory exists; refusing to overwrite")
    quotes = None
    if args.quotes:
        from alpaca.data.historical import StockHistoricalDataClient  # noqa: PLC0415

        from semiedge.config.settings import AppSettings  # noqa: PLC0415

        key, secret = AppSettings().alpaca_credentials()
        client = StockHistoricalDataClient(key, secret)

        def quotes(sym: str, ts: Any) -> float | None:
            return quote_half_spread(client, sym, ts)

    report = run(args.data_dir, args.stage_b, quotes)
    args.output.mkdir(parents=True)
    (args.output / "stage_c.json").write_text(json.dumps(report, default=float), encoding="utf-8")
    sys.stdout.write(json.dumps({k: v["decision"] for k, v in report["results"].items()},
                                default=float, indent=1) + "\n")  # fmt: skip


if __name__ == "__main__":
    main()
