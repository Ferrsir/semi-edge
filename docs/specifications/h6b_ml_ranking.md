# Specification: H6b, a daily machine-learning ranking with multi-day holds

Status: **PROPOSED 2026-11-30, before any H6b statistic.** Every rule below is fixed by the
commit that merges this file (ground rule 3). A later change needs a dated change-log entry, a
reason, and results under both versions.

## Why this test exists

H6 asked whether holding for days pays more than day trading, with a trained model filtering a
daily trigger. It failed before training: the trigger fired 910 times in 2016-2022, too rarely
for the model's 1,000-event minimum (`docs/results/h6_ml_multiday.md`). The question was never
answered. H6b asks it with a design that has enough data: every session, the model scores every
stock, and the three highest-scored stocks are bought and held for a fixed number of sessions.

## Disclosure (what has been seen of this universe)

- Universe, data, validation, blocks, holds, costs and the 16 features are H6's
  (`docs/specifications/h6_ml_multiday.md`, with its change log). The bars of U60H and SPY were
  fetched and validated for H6 (`docs/research/evidence/h6-validation.md`).
- What H6 computed and what was looked at: H6 built its event table, which computed each of the
  910 trigger events' outcomes for every hold; only counts were read (910 events, all scorable,
  436 labeled events in the first fold). No aggregate of any outcome was computed or inspected,
  and no model was trained. No other statistic of this universe exists.
- H6b's eligible stock-days include H6's 910 trigger events. Their outcomes were never
  aggregated or read; only their count and scorability were.
- H6b is the second test of the same question on the same universe, after a design failure in
  which no model was trained and no performance aggregate was computed. It is an adaptive
  redesign: H6's event frequency and scorability counts informed it (F-763). Both are in the
  registry; H6b's own family-wise correction covers its three holds.
- Survivorship bias applies (today's 60 large caps). Returns are price returns.

## Stock-days (replacing H6's trigger)

Every session `d` in the sample and every U60H stock with `s_{d-1}` and `s_d` defined (positive
and finite, H6's definition) and a bar on `d` is an **eligible stock-day**, decided at the close
of `d`. Its 16 features are H6's features at `d` (feature 15 keeps its H6 definition: the number
of H6 triggers on `d`). Nothing else filters a stock-day.

## Outcomes, R and labels

Exactly H6's, for each hold `h` in {1, 3, 5}: entry at the open of `d+1`, exit at the close of
`d+h`, one status per stock-day, the first that applies in this order (F-761, as H6's reviewed
engine): **incomplete** (the exit session `d+h` is after the last fetched session), unfillable,
unscorable stock, unscorable benchmark, ok; market-adjusted and cost-adjusted `R_h` in units of `s_d * sqrt(h)`,
decision cost 10 bps and stress cost 20 bps per side, label `y_h = 1` if `R_h > 0`. Every
stock-day is scored on its own; holds may overlap.

## Model and development (per hold)

- Model, settings, NaN handling, the empty-feature rule and the training failure rules are H6's
  (H5's model on the 16 features). An engine review with future-poisoning, prefix and
  label-boundary tests comes before any statistic, as in H6.
- Label availability and folds are H6's: development uses only stock-days whose exit is on or
  before 2022-12-30; folds train on 2016-2018, 2016-2019, 2016-2020 and 2016-2021 (events
  exiting before the prediction year) and predict 2019, 2020, 2021 and 2022.
- **Selection rule (no threshold):** on each session, the three eligible stock-days with the
  highest scores are **selected** (ties: higher score first, then symbol name ascending); fewer
  than three if fewer are eligible. **Accepted** stock-days are selected and ok.
- **Development gate, per hold,** on the pooled out-of-fold predictions for 2019-2022: the mean
  `R_h` of accepted stock-days is above 0 **and** above the mean `R_h` of all ok eligible
  stock-days. Otherwise that hold fails in development and is not tested on V. A hold whose
  training fails (fewer than 1,000 labeled events or one class) also fails. If every hold fails,
  H6b is FAILED in development and no V statistic is computed.
- Development report per hold, fold and pooled: eligible, ok and failed counts by status,
  selected and accepted counts, mean and median R and win rate at both costs for accepted and all
  ok stock-days, fold AUC on all ok stock-days, and the permutation importance of the 2022-fold
  model (H5's settings).

## Freeze

As H6: one committed record before any V statistic with the engine commit, `uv.lock` hash,
feature list, data hashes, validation report hash, development report hash, and for each hold
either its final model's hash (trained on all usable ok D stock-days of that hold) or its
development failure and reason; reconciled with the development report and the engine identity
before any V session is used, models rebuilt from D only and hash-matched.

## Test on V (once; per hold that passed development)

Every V stock-day is scored before any V outcome is computed. Selection as above, per session.
Incomplete stock-days (exit after 2026-11-27) are left out and counted, as in H6's change log;
W6 is also reported with them counted as missing.

- **X1:** at least 300 accepted stock-days.
- **X2:** mean `R_h` of accepted stock-days above 0, and the one-sided lower bound above 0, with
  H6's moving-block bootstrap (blocks of 10 sessions, 10,000 draws, seed 20261130, the
  `100 * 0.10 / 3` percentile).
- **X3:** mean `R_h` of accepted stock-days above the mean of all ok eligible V stock-days.
- **X4:** mean `R_h` of accepted stock-days at the stress cost above 0.
- **X5:** with every V session ranked by the sum of its accepted `R_h` (zero sums included, ties
  to the earlier date), the mean of the accepted stock-days outside the top five sessions is
  above 0.
- **X6:** at most 5% of all eligible V stock-days, and at most 5% of selected ones, are not ok
  (incomplete ones left out).

H6b passes for a hold that meets X1 to X6. Reported whatever the outcome, per hold: counts, gate
values, the bound, mean and median R and win rate at both costs for accepted and all, by year, by
stock and by weekday, V AUC, the realised number of distinct stocks held, and the commands and
hashes.

## Account view (reported, not a gate)

For a hold that passes (F-762): each accepted V stock-day buys, at the open of `d+1`, a position
worth `0.25 / h` of the portfolio's value at that open (marked at the opens), pays the decision
cost on entry and exit, and is sold at the close of `d+h`. Positions are independent, so the same
stock can be held in several overlapping positions. At entry this gives at most 3 x h x 0.25/h =
75% gross exposure and at most h x 0.25/h = 25% in any one stock, the `5k` profile's caps; prices
may drift positions above that between entry and exit, which is reported. Money not invested
earns nothing. Reported: compound annual return and maximum drawdown (daily closes) on V, next to
SPY held over the same span.

## If it passes / if it fails

A pass leads, each in its own PR, to a strategy spec under the unchanged `5k` profile, a frozen
forward SIM ledger of 120 sessions with its pass rule fixed first, and paper orders only after
that ledger passes and the owner decides. Live trading stays prohibited. A failure is recorded
with every number above; nothing is changed to rescue it.

## Change log

- 2026-11-30, before any data statistic, after the pre-data review (Codex FAIL at `5432e5a`,
  F-761..F-763): incomplete is checked first, as in H6's engine (F-761); the account view's
  allocation is fixed (F-762); H6b is registered as proposed and the disclosure narrowed (F-763).
