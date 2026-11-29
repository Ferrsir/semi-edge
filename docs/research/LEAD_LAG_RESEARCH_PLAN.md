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
  start of its minute, so bar m of a session covers [open + m min, open + m + 1 min) and is
  complete only at open + m + 1 min.
- **Quotes.** Before any analysis, check whether Alpaca serves historical SIP NBBO quotes for the
  discovery period at a usable size and rate, and record the answer in the data report. The cost
  rule below covers both outcomes.
- **Provenance.** Every fetch writes a manifest with the source, feed, adjustment, symbol, date
  range, fetch time, row count and file SHA-256. Raw downloads stay git-ignored and re-creatable.
- **Validation, before any statistic.**
  - Apply the shared placeholder-bar rule (recovery audit §6) and count what it masks per symbol.
    For minute bars a zero-volume bar is also missing.
  - Reject bars with high < low, open or close outside [low, high], non-positive prices, duplicate
    timestamps, or timestamps outside the session from `TradingCalendar` (early closes included).
  - A missing minute is missing. Prices are never forward-filled.
  - Before each cross-symbol computation, assert coverage: the count of aligned minutes per day per
    pair, and zero NaN in the rows used after alignment. Report the counts next to every result.
  - A run of absent minutes during the session for one symbol is reported as a probable halt.
  - Split adjustment is checked against the corporate-actions ledger (#18) for the sample.

## Periods and what earlier work has seen

| Block | Dates | Use |
|---|---|---|
| Discovery (D) | 2019-01-02..2022-12-30 | Stages A to C, selection |
| Validation (V) | 2023-01-03..2024-11-12 | H1 Stage V, once |
| Examined (E) | 2024-11-13..2026-11-13 | Descriptive only, labelled |
| Forward (F) | from the first session after the H1 strategy spec merges | Frozen SIM ledger |

Earlier SEMI-EDGE tests have already read:

| Data | Symbols | Dates | Tests |
|---|---|---|---|
| Daily bars | U16, SMH, QQQ | 2016-01-04..2026-11-13 | momentum_v1, dip_v1, swing_v1, trend_v1 |
| Daily bars | the 64 added U80 names | 2016-01-04..2026-11-13 | dip_v1 replication, skill_follow_v1, swing_v1, trend_v1 |
| Daily bars | X60, Y60 | 2016-01-04..2026-11-13 | swing_v1, trend_v1 |
| 5-minute bars | U16, SMH, QQQ | 2024-11-13..2026-11-13 | intraday_v1 and the five later same-day tests |
| 5-minute bars | the 64 added U80 names | 2024-12-16..2026-06-30 | skill_follow_v1 (development; its holdout was not run) |

D and V are therefore previously examined periods seen at a new resolution: their daily outcomes
for every symbol here are known. Results on D and V are historical evidence, and only F is
untouched. V's minute bars are fetched only after the H1 selection is committed, so V cannot
inform selection by accident. E is never used as confirmation.

## Definitions

Times are bar indices within one session. For symbol X, `O_X(m)` and `C_X(m)` are bar m's open
and close. `M` is the number of bars in the session from `TradingCalendar` (390, or fewer on an
early close).

1. **Minute return.** `r_X(m) = ln C_X(m) - ln C_X(m-1)` for m >= 1, and
   `r_X(0) = ln C_X(0) - ln O_X(0)`. Overnight returns are excluded.
2. **Sector factor, ordered pair (A, B).** `S_AB(m)` is the equal-weight mean of `r` over the 14
   stocks other than A and B with a bar at m (at least 10 required, else missing). Excluding both
   stocks keeps A and B out of each other's factor.
3. **Sector factor as leader of B.** `S_B(m)` is the same mean over the 15 stocks other than B (at
   least 11 required). In these tests the sector is the predictor, so no sector factor enters the
   residuals or controls and QQQ is the only factor. SMH as leader of B works the same way with
   `r_SMH(m)` in place of `S_B(m)`; it is reported separately because SMH holds B.
4. **Residual return.** Stock-pair tests: for X in {A, B},
   `e_X(m) = r_X(m) - a_X - bQ_X * r_QQQ(m) - bS_X * S_AB(m)`. Sector-leader tests: the leader's
   residual is `e_L(m) = L(m) - a_L - bQ_L * r_QQQ(m)` with `L = S_B` or `r_SMH`, and the target's is
   `e_B(m) = r_B(m) - a_B - bQ_B * r_QQQ(m)`. All coefficients are OLS estimates, with an intercept,
   on every complete minute m >= 1 of the previous 20 sessions, refreshed each day. A day is skipped
   for that test, and counted, if fewer than 15 of those sessions are complete or the design matrix
   has a condition number above 1e8.
5. **Window sums.** `W_X(t, k) = sum of e_X(j) for j = t-k+1..t` for X in {A, B} (A is the leader
   L in sector-leader tests), and likewise `WQ(t, k)` and `WS(t, k)` for the raw QQQ return and the
   raw sector factor `S_AB` over the same past minutes.
6. **Standardised signal.** `z_X(t, k) = W_X(t, k) / sd_X`, where `sd_X` is the standard deviation
   of `W_X(j, k)` over every bar j in the same 30-minute bucket as t in the previous 20 sessions.
   At least 100 such values are required, else there is no signal at t. Buckets are counted from
   the open: bucket `floor(t / 30)`, so a full session has 13 (09:30-10:00 is bucket 0, 15:30-16:00
   is bucket 12) and an early close has fewer.
7. **Decision time.** Bar t is complete at open + t + 1 min. The decision uses only bars up to and
   including t, plus betas and scales from earlier sessions.
8. **Fill and exit.** Primary: entry at `O_B(t+2)` and exit at `O_B(t+2+h)`, which allows up to a
   minute for data to arrive and an order to reach the market. Optimistic sensitivity: entry
   `O_B(t+1)`, exit `O_B(t+1+h)`. Delayed sensitivity: entry `O_B(t+3)`, exit `O_B(t+3+h)`. The
   horizon h is the same in all three.
9. **Eligible decisions.** `t >= 5` and `t + 3 + h <= M - 1`, so the delayed exit bar exists for
   every horizon tested, including on early closes. This bound comes from the calendar, not from
   the data. A signal at t needs only data up to t: every bar of A and B in `[t-k+1, t]`, the QQQ
   and sector bars in the same window, and the betas and scales of definitions 4 and 6.
10. **Scoring.** An outcome is scorable if the open bars it uses (B's, and for `y` also QQQ's and
    the factor stocks') at the entry and exit of definition 8 are present. A signal with an
    unscorable outcome stays in the signal record, marked unscorable, and is left out of the
    statistics. In each block, if more than 5% of a test's signals are unscorable, that test fails
    in that block, and the report gives the share for every test. Missing future bars therefore
    never change which signals exist.

## Stage A: structure (Discovery only, descriptive)

On D, report:

- contemporaneous correlation matrices of minute returns, raw and residual, by year;
- cross-correlations of residual returns at lags -10..+10 minutes for every ordered pair, with
  day-block bootstrap 95% intervals;
- the lag with the largest absolute cross-correlation per pair, with its interval;
- the same on 5-minute bars, to show what coarser bars hide.

Stage A selects nothing. A high correlation at some lag is not a signal, and the lag that looks
best in A is not carried forward by itself.

## Stage B: predictive test (Discovery)

Relations: every ordered pair (A, B) of the 16 stocks (240), plus the sector factor and SMH as
leaders of each stock (32), for k in {1, 5} and h in {5, 15, 30}: 272 x 2 x 3 = **1,632 tests**.
This family is fixed. The factor construction above is the only one tested.

Model for each test, over every eligible decision bar t in D:

`y = c + beta * z_A(t, k) + g1 * z_B(t, k) + g2 * WQ(t, k) + g3 * WS(t, k) + bucket dummies + u`

where `y` is B's residual return over the trade. Stock-pair tests:
`y = ln(O_B(t+2+h) / O_B(t+2)) - bQ_B * ln(O_QQQ(t+2+h) / O_QQQ(t+2)) - bS_B * F`, with `F` the mean
over the 14 factor stocks of `ln(O(t+2+h) / O(t+2))` and B's betas from definition 4. Sector-leader
tests: `y = ln(O_B(t+2+h) / O_B(t+2)) - bQ_B * ln(O_QQQ(t+2+h) / O_QQQ(t+2))` with B's QQQ-only
beta, and the `g3` term is dropped. Every regressor is known at decision time. Bucket dummies are
the 13 buckets of definition 6 less one (bucket 0 is the reference). A test with fewer than 500
scorable observations or a singular design is recorded as failed and stays in the family as not
rejected.

Inference and multiple testing:

- Statistic: `T = beta_hat / se`, with `se` clustered by day. The hypothesis is one-sided,
  H0: beta <= 0 (B follows A).
- Bootstrap: 1,000 resamples of whole days drawn with replacement from D, the same days for all
  1,632 tests in a resample (so cross-stock dependence within a day is kept), seed 20261128. Each
  resample refits every test and computes the null-centred statistic
  `T* = (beta* - beta_hat) / se*`. A test whose refit fails in a resample contributes plus
  infinity to that resample's maximum, which raises the critical value and can only make
  rejection harder. A test that fails to fit on D itself is not rejected.
- Romano-Wolf stepdown at 5% family-wise error: order the tests by T; at each step take the 95th
  percentile of the resample maxima of T* over the tests not yet rejected; reject every remaining
  test whose T exceeds it; repeat until a step rejects nothing.
- Incremental value: for each rejected test, three walk-forward folds inside D (fit 2019, score
  2020; fit 2019-2020, score 2021; fit 2019-2021, score 2022). The out-of-sample R-squared of the
  full model over the same model without `z_A` must be positive in at least 2 of the 3 folds and
  positive when the three scored years are pooled.

## Stage C: economic event study (Discovery)

For each relation that passes B, with its k and h:

- **Events.** Long event at t: `z_A(t, k) >= 3` and `|z_B(t, k)| < 1`. Short event: `z_A <= -3`
  and `|z_B| < 1`, recorded descriptively only; a tradable candidate is long-only under the risk
  policy. Long and short events have separate cooldowns: after a long event the next long event
  for the same ordered pair, k and h is no earlier than t + 30, and the same holds for short
  events. A short event never suppresses a long one.
- **Outcome.** Raw net return of the long trade in bps:
  `10,000 * ln(exit / entry) - cost_in - cost_out`, using the fill and exit of definition 8.
- **Cost, per side, in bps.** `cost = spread_part + 5`. When quotes are available, `spread_part`
  is the half-spread of the last NBBO quote at or before the fill time, accepted only if it is no
  older than 2 seconds, bid > 0, ask > bid and the spread is at most 1% of the mid; a rejected
  quote is replaced by that symbol's median accepted half-spread for the same day, and a day with
  no accepted quote for the symbol drops its events (counted). When no historical quotes are
  available, `spread_part` is 5 bps and every result is labelled "cost assumed, not measured".
  The grid of 2 and 10 bps in place of the fixed 5 is reported as sensitivity.
- **Days.** A day's net is the sum of its events' net returns. The 5 best days are the 5 with the
  highest day net.
- **Gates**, at the decision cost:
  - C1: the mean net return per event is above 0, and its 95% lower bound is above 0. The bound
    is the 5th percentile of the mean over 1,000 resamples of whole D days with replacement (seed
    20261128), each resample's mean taken over every event on the drawn days;
  - C2: the mean net return is above 0 after removing every event on the 5 best days;
  - C3: at least 300 events on at least 60 distinct days;
  - C4: total net is positive and the 5 best days hold at most 25% of it;
  - C5: the mean net return is above 0 with the delayed fill and exit.
- **Report**, for every relation, pass or fail: event count and days, mean, median, interval, win
  rate, the same at 2 and 10 bps and with the optimistic fill, results by year, by 30-minute
  bucket and by volatility tercile (prior day's QQQ realised volatility), and the short events.
- **Power.** The report gives the day-block bootstrap standard error of the mean. If it is larger
  than the round-trip decision cost, the design cannot tell a profitable effect from zero, and
  the report says so instead of reading the point estimate.

## Selection and Stage V

At most three candidates go to V. A candidate is a tuple (relation, k, h) that passes every C
gate. Tuples are ordered by C1 lower bound (higher first), then event count (higher first), then
relation name, k and h (ascending). Each relation contributes at most its first tuple in that
order, and the first three relations' tuples are selected. The list and every parameter are
committed, with the count of tests run, before V's bars are fetched.

V runs once per candidate on 2023-01-03..2024-11-12 with the rules unchanged:

- V1: mean net at the decision cost above 0, and Holm-adjusted p-value below 0.05 across the
  selected candidates. For a candidate with V mean `m`, draw 1,000 resamples of whole V days with
  replacement (seed 20261128), take each resample's mean `m*` over its events, and set
  `p = (1 + #{m* - m >= m}) / 1,001`, the one-sided p-value of the null-centred bootstrap;
- V2: mean net above 0 with 10 bps per side in place of 5;
- V3: mean net above 0 without the 5 best days;
- V4: at least 100 events.

H1 passes for a candidate that meets V1 to V4. If nothing passes B, C or V, the result is reported
as a null result and H1 becomes FAILED in the strategy registry. The plan does not then widen
thresholds, add horizons or factor definitions, or try another bar size on D or V.

## After Stage V

A candidate that passes V becomes a strategy spec (entry order and its price cap, spread limit,
stop, target, time exit, signal expiry, sizing under the unchanged `5k` profile) written before
its portfolio replay. Choosing those exit and sizing rules uses D and V, so the replay is
development and is labelled that way.

The confirmation is the forward SIM ledger on F. The strategy spec fixes, before F starts: the
frozen version, a duration of exactly 120 sessions with no early stop except for a safety halt,
the record of every eligible and rejected signal with quote and timing, and the pass rule (mean
net return per trade above 0 with a day-block bootstrap 90% lower bound above 0, and median
realised entry slippage no worse than the cost assumed). Paper orders wait for the execution
path (recovery audit §5) and an owner decision.

## H2, H3 and H4

Each later hypothesis is its own test family with its own family-wise error control, and its
count is added to the registry. None may change H1's family.

**H2, sector confirmation.** Predictors, fixed now: the share of the 16 stocks above session VWAP,
the equal-weight sector return over the last 5 and 15 minutes, its change between those two
windows, and the sector's volume over the last 15 minutes relative to the same window's 20-session
median. The target is a stock whose own `|z(t, 5)| < 1`. Data, periods, fill, cost and inference
are H1's. Its full spec, with equations and its test count, is committed before the H1 Stage A
report is opened; if that does not happen, H2 is confirmed only on F.

**H3, temporary divergence.** For pairs with a stable residual relation in Stage A, what follows a
large divergence of their residual spread: the laggard catches up, the leader reverses, both move
with the market, or the divergence continues. H3 chooses pairs from Stage A, so it can be
confirmed on V only if its spec is committed before H1's V results are read; otherwise only on F.
Regression or Granger significance is not a result; the test is net return per event.

**H4, oversold recovery with a sector turn.** Whether the `dip_v1` oversold condition does better
when SMH and the sector factor turn up on the minute bars before the stock does, and whether a
stock-specific decline behaves differently from a sector-wide one. Every daily bar from 2016 to
2026 has been read already, so a daily retest of H4 would not be new evidence. H4 is tested on the
1-minute timing of entries. Its spec is committed before any H4 statistic is computed and lists
which H1 outputs its author had seen; it is confirmed on V only if committed before H1's V
results are read, otherwise only on F.

## What this plan will not do

- Claim anything below one minute. If Stage A puts the useful lag mostly inside the first minute,
  the finding is that 1-minute bars cannot resolve it. A sub-minute study needs trade and quote
  timestamps and its own data plan and spec.
- Use E as validation, retune on F, or call a result validated on D alone.
- Change risk limits, add leverage or short selling, or expand the universe beyond semiconductors
  to find a passing result.

## Order of work

1. Merge this plan (docs PR, Codex review).
2. Shared placeholder-bar helper and its loader test (recovery audit §6).
3. 1-minute data fetch for D only, manifests, the validation report and the quote availability
   check. No statistic is computed before the validation report is committed.
4. Stage A report.
5. Stage B and C engine, with a future-poisoning test (changing any bar after t must not change a
   decision at t), a prefix test (a run cut at day d gives the same decisions up to d), and tests
   for factor exclusion, singular designs and the eligibility bounds; then an independent review
   of the engine; then the D run.
6. Selection commit, V fetch, V run, report.

## Change log

- 2026-11-28: first version (`ed56605`). Revised the same day before any data was fetched, after
  Codex review F-196 to F-199: explicit equations and timestamps, pair-excluded sector factor,
  the Romano-Wolf procedure written out, three discovery folds, Holm across V candidates, fixed
  cost and day definitions, an exposure inventory, and forward-test terms (`a241ead`).
- 2026-11-28, second revision before any data, after the Codex re-review of `a241ead`: complete
  sector-leader equations and 13 buckets (F-196), the V1 p-value algorithm and a conservative
  bootstrap failure rule (F-197), separate long and short cooldowns and a total order on
  candidates (F-198), signals independent of future bars with an unscorable-outcome gate (F-201).
- 2026-11-29, before any statistic of any stage: definition 4's "complete session". Version 1 (as
  written): every calendar minute 1..M-1 is usable for the target and every regressor. The
  block D validation report (`docs/research/evidence/minute-validation-discovery.md`, `066ec21`)
  shows that SIP 1-minute bars lack many minutes for the thinly traded names (SMCI 56%, VRT 33%,
  ASML 28%, SNPS 21% of minutes), so under version 1 those stocks have almost no complete
  sessions and their relations cannot be estimated. Version 2: a session is complete when at
  least 95% of its calendar minutes 1..M-1 are usable; training still uses only usable minutes
  and nothing is filled. The 95% figure comes from the validation report's coverage column only.
  Every stage is reported under both versions; version 2 is the decision version for Stage B,
  C and V. No other definition changes.
- 2026-11-29, before any Stage B statistic (Codex review of `2c0e97e`, F-312/F-315): (1) bucket
  dummies are included only for buckets that can hold an eligible decision of a full session
  under definition 9, so with h = 30 the 15:30-16:00 bucket (which no decision can reach) has no
  dummy; this follows from the calendar bounds alone. (2) The outcome's factor term F averages
  the open-to-open changes of the factor stocks present at both opens, with at least 10 of the 14
  required, the same rule definition 2 already applies to the sector factor; otherwise the
  outcome is unscorable.

