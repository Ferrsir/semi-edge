# Quote availability check (lead-lag plan, step 3)

Run 2026-11-29 with `docs/research/evidence/quote_probe.py` (read-only Alpaca historical data,
SIP feed): NBBO quotes for one minute (15:00-15:01 UTC) on sample days.

| Symbol | Day | Quotes in that minute |
|---|---|---|
| NVDA | 2019-03-05 | 1,223 |
| ASML | 2019-03-05 | 975 |
| NVDA | 2021-06-15 | 688 |
| SMCI | 2020-09-15 | 0 |

Historical SIP quotes exist for block D, with fields bid/ask price, size, exchange and
conditions. Fetching every quote is not practical (about 1,000 updates per minute per symbol),
so Stage C fetches, per event, the quotes in the 2 seconds before the fill time and applies the
plan's quote rule (latest quote at or before the fill, no older than 2 s, bid > 0, ask > bid,
spread at most 1% of mid). SMCI returned no quotes on the sampled minute; any event without an
accepted quote uses the plan's same-day median fallback, and a day with no accepted quote drops
its events (counted). No statistic of any stage was computed for this check.
