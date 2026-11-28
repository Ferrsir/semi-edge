# Lead-lag research plan

Status: PROPOSED, 2026-11-28. Author: Claude Code (lead). This plan is written before any
1-minute bar or quote has been fetched for this project. Its rules freeze at the commit that
merges it into `main`. A change after that point needs a dated entry in the change log at the
end, a reason, and results reported under both versions (ground rule 3).

## Question

Can information about stock A that is observable at time t predict a move in stock B after t
that is large enough to trade after realistic costs? Two semis rising in the same five-minute bar
does not show that one predicted the other. This plan tests for a measurable delay, then tests
whether the delayed part of the move pays for the trade.

## How this differs from what already failed

`skill_follow_v1` B1 and B2 (`docs/results/skill_follow_v1.md`) tested the owner's sector-follow
idea once a day: at 10:00, if the sector index was up 0.5% from the prior close, buy the laggards
(B1, -0.035R) or the leaders (B2, -0.057R) and hold them to 15:55. That design could not see a
delay. It looked at one fixed time per day, on 5-minute bars, used the index rather than a named
leader, did not remove the market and sector factor, and held for five to six hours, so any
catch-up of a few minutes was buried in the rest of the session.

H1 to H3 below differ on each of those points: events at any minute of the session, 1-minute
bars, a named leader and follower, returns after removing QQQ and the sector, and horizons of 5 to
30 minutes. H4 reuses the oversold condition from `dip_v1`, which passed its own holdout and failed
its replication, and asks whether a sector turn adds information to it. Nothing in this plan
retests `dip_v1` S1, `swing_v1` R3 or B1/B2 as they were specified.

## Data

- **Bars.** Alpaca SIP 1-minute bars, regular session only, raw and split-adjusted, for the 16
  stocks in `config/universe.yaml` plus SMH, SOXX, QQQ and SPY. Alpaca time-stamps a bar with the
  start of its minute, so bar t covers [t, t+1 min) and is complete only after t+1.
- **Quotes.** Before any analysis, check whether Alpaca serves historical SIP NBBO quotes for the
  development period at a usable size and rate. If it does, store the quote nearest each modelled
  fill (at or before the fill time) and use the quoted half-spread as part of the cost. If it does
  not, use the cost grid below and label every result "cost assumed, not measured".
- **Provenance.** Every fetch writes a manifest with the source, feed, adjustment, symbol, date
  range, fetch time, row count and file SHA-256. Raw downloads stay git-ignored and re-creatable.
- **Validation, before any statistic.**
  - Reuse the shared placeholder-bar rule (recovery audit §6) and count what it masks per symbol.
  - Reject bars with high < low, open or close outside [low, high], non-positive prices, duplicate
    timestamps, or timestamps outside the session from `TradingCalendar` (early closes included).
  - A missing minute is missing. Prices are never forward-filled, and no event is taken whose
    signal window or fill bar is missing for either stock.
  - Before each cross-symbol computation, assert coverage: the count of aligned minutes per day per
    pair, and zero NaN after alignment in the rows used. Report the counts next to every result.
    A comparison that drops missing rows answers a smaller question than it claims.
  - Mark LULD halts as missing where the data shows them (a run of absent minutes during the
    session) and report them.
  - Split adjustment is checked against the corporate-actions ledger (#18) for the sample.

## Periods

| Block | Dates | Use | What earlier work has seen |
|---|---|---|---|
| Discovery (D) | 2019-01-02..2022-12-30 | Stages A to C, selection | Daily bars read by dip_v1 and swing_v1. No intraday data read |
| Validation (V) | 2023-01-03..2024-11-12 | Stage V, once | Daily bars read. No intraday data read |
| Examined (E) | 2024-11-13..2026-11-13 | Descriptive only, labelled | 5-minute bars read by six same-day tests and by B1/B2 |
| Forward (F) | first session after the H1 engine merges, at least 60 sessions | SIM ledger | Nothing |

V's minute bars are not fetched until the selection from D is locked in a commit, so V cannot leak
into selection by accident. E is never used as confirmation. F is the only untouched evidence.

## Definitions used by every stage

- Minute log return `r(t) = ln(C(t) / C(t-1))` within a session; the first minute of a session
  uses the open. Overnight returns are excluded.
- Residual return. For each stock, `e(t) = r(t) - b_Q * q(t) - b_S * s(t)`, where `q` is QQQ's
  return and `s` is a sector factor. The betas come from a regression over the previous 20
  sessions only, refreshed daily, so day d uses betas known at the close of d-1. Two sector factors
  are reported: SMH, and an equal-weight average of the other 15 stocks ("sector ex-target"). SMH
  holds the target, which links the two mechanically, so the ex-target factor is primary.
- Standardised signal. `z_A(t, k)` is A's residual return over the last k minutes divided by the
  standard deviation of the same quantity at the same time of day (30-minute buckets) over the
  previous 20 sessions.
- Decision and fill. A signal computed from bar t is known when bar t completes, at t+1. The
  primary assumption fills at the **open of bar t+2**, which allows up to a minute for the data to
  arrive and the order to reach the market. Sensitivities: the volume-weighted price of bar t+1
  (optimistic) and the open of bar t+3 (one more minute of delay).
- Decision window. Signals are taken from 09:35 to 15:30 ET, so every horizon ends before 16:00.
- Cost grid, per side, on top of any measured half-spread: 2, 5 and 10 bps. The decision cost is
  5 bps per side. The quoted half-spread replaces the grid's spread part when quotes exist.

## Stage A: structure (Discovery only, descriptive)

On D, report:

- contemporaneous correlation matrices of minute returns, raw and residual, by year;
- cross-correlations of residual returns at lags -10..+10 minutes for every ordered pair, with
  day-block bootstrap 95% intervals;
- the lag with the largest absolute cross-correlation per pair, with its interval;
- the same with returns on 5-minute bars, to show what the coarser bars hide.

Stage A selects nothing. A high correlation at some lag is not a signal, and the lag that looks
best in A is not carried forward by itself.

## Stage B: predictive test (Discovery)

For every ordered pair (A, B) of the 16 stocks (240 relations), plus the sector ex-target factor
and SMH as leaders of each stock (32), for leader windows k in {1, 5} minutes and horizons h in
{5, 15, 30} minutes: 272 x 2 x 3 = **1,632 tests**.

Regression of B's residual return from the fill (open of t+2) to t+2+h on `z_A(t, k)`, with
controls B's own `z_B(t, k)`, the QQQ and sector returns over the same window, and time-of-day
dummies. Inference uses standard errors clustered by day and a day-block bootstrap (1,000
resamples of whole days, so every stock's same-day observations stay together).

Multiple testing: a relation passes Stage B only if its coefficient survives the Romano-Wolf
stepdown at 5% family-wise error across all 1,632 tests (same day-block bootstrap) and is in the
expected direction (positive: B follows A).

Incremental value: for each passing relation, a walk-forward inside D with yearly folds (fit on
earlier years, score the next) must show positive out-of-sample R-squared over the null model,
which has the same controls without `z_A`, in at least 3 of the 4 folds.

## Stage C: economic event study (Discovery)

For each relation that passes B:

- Event: `z_A(t, k) >= 3` while B has not moved with it, `|z_B(t, k)| < 1`. One event per pair
  per 30 minutes (the first one counts). The event study records both signs; a tradable candidate
  is long-only, matching the risk policy.
- Outcome: B's return from the fill to t+2+h, minus the cost, in bps. No stop or target in Stage C.
- Gates, all at the decision cost of 5 bps per side:
  - C1: mean net return > 0, with the day-block bootstrap 95% lower bound > 0;
  - C2: mean net return > 0 with the 5 best days removed;
  - C3: at least 300 events on at least 60 distinct days;
  - C4: the 5 best days hold at most 25% of the total net return;
  - C5: mean net return > 0 under the t+3 fill sensitivity.
- Reported for every relation, pass or fail: event count, mean, median, interval, win rate, the
  same at 2 and 10 bps, results by year, time-of-day bucket and volatility tercile (by the prior
  day's QQQ realised volatility).

Power check: with n events and a per-event standard deviation sigma, the standard error of the
mean is sigma / sqrt(n). Stage C reports sigma from D. If sigma / sqrt(300) is larger than the
round-trip decision cost (10 bps), the design cannot tell a profitable effect from zero, and the
report says so instead of reading the point estimate.

## Selection and Stage V

At most three (relation, k, h) candidates go to V: the ones passing every C gate, ranked by the C1
lower bound. The candidate list and every parameter are committed before V's bars are fetched,
together with the count of tests run (1,632 in B plus the C relations).

V runs once per candidate on 2023-01-03..2024-11-12, with the rules unchanged:

- V1: mean net at 5 bps per side > 0, one-sided day-block bootstrap p < 0.05;
- V2: mean net at 10 bps per side > 0;
- V3: mean net > 0 with the 5 best days removed;
- V4: at least 100 events.

If nothing passes Stage B or C, or nothing passes V, the result is reported as a null result and
H1 becomes FAILED in the strategy registry. The plan does not then widen the thresholds, add
horizons or try another bar size on the same blocks.

## After Stage V

A candidate that passes V becomes a strategy spec (entry, spread limit, stop, target, time exit,
expiry, sizing under the unchanged `5k` profile) written before its portfolio replay. The replay
uses the existing engines and their actual-fill risk caps. Its forward test is a SIM ledger on F,
frozen at the start, with every eligible and rejected signal recorded with quote and timing. Paper
orders wait for the execution path (recovery audit §5) and an owner decision.

## H2: sector confirmation

H2 asks whether breadth across the 16 names (the share of stocks above session VWAP, the
equal-weight sector return over the last 5 and 15 minutes, its acceleration, and relative
volume) predicts the residual return of stocks that have not yet moved, beyond Stage B's null
model. It uses the H1 data, periods, fill and cost rules, inference and multiple-testing method.
Its predictor list, test count and gates are added to this plan as a dated change-log entry
before Stage B results are read. Otherwise H2 waits for H1's report and gets its own spec.

## H3: temporary divergence

For pairs with a stable residual relation in Stage A, H3 asks what follows a large divergence of
their residual spread: the laggard catches up, the leader reverses, both move with the market, or
the divergence continues. Event outcomes are classified into those four and modelled with a
regularised logistic regression on features known at the event, trained on D with yearly
walk-forward folds. H3 gets its own spec, written after H1's Stage A report and before any H3
model is fit. Regression or Granger significance alone is not a result; the test is net return
per event on V.

## H4: oversold recovery with a sector turn

H4 asks whether the `dip_v1` oversold condition does better when the sector has started to recover
first (SMH and the sector ex-target factor turning up on the minute bars before the stock does),
and whether a stock-specific decline behaves differently from a sector-wide one. Every daily bar
from 2016 to 2026 has already been read by dip_v1, its replication and swing_v1, so a daily-bar
retest of H4 would not be fresh evidence. H4 is tested only on the 1-minute timing of entries in D
and V, and on F. It gets its own spec before its data is read.

## What this plan will not do

- Claim anything below one minute. If Stage A puts the useful lag mostly inside the first
  minute, the finding is that 1-minute bars cannot resolve it. A sub-minute study would need trade
  and quote timestamps and its own data plan and spec.
- Use E as validation, retune on F, or call a result validated on D alone.
- Change risk limits, add leverage or short selling, or expand the universe beyond semiconductors
  to find a passing result.

## Order of work

1. Merge this plan (docs PR, Codex review).
2. Shared placeholder-bar helper and its loader test (recovery audit §6).
3. 1-minute data fetch for D only, manifests, the validation report and the quote availability
   check. No statistic is computed before the validation report is committed.
4. Stage A report.
5. Stage B and C engine, with a future-poisoning test (changing any bar after t must not change
   a decision at t) and a prefix test (a run cut at day d gives the same decisions up to d), then
   an independent review of the engine, then the D run.
6. Selection commit, V fetch, V run, report.

## Change log

- 2026-11-28: first version.
