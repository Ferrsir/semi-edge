# Specification: H5, a machine-learning filter for intraday semiconductor signals

Status: **PROPOSED 2026-11-30, before any H5 statistic has been computed and before any bar of the
validation block V has been fetched.** Every rule below is fixed by the commit that merges this
file (ground rule 3). A later change needs a dated change-log entry, a reason, and results under
both versions.

## Why this test exists

On 2026-11-30 the owner asked for "a very refined signal finder for semiconductor / tech stocks"
that does deep research and backtests, uses a neural network or similar model, then watches live
data for similar signals and filters them into trades. The registry
(`docs/research/STRATEGY_REGISTRY.md`) records thirteen failed or retired hypotheses: hand-written
rules, some with several variants, the H1 lead-lag regression family, and the cross-asset
`xtrend_v1`. H5 tests a different design: a simple trigger that fires often, and a trained model
that decides which of its events to take. In the literature this is meta-labeling (Lopez de
Prado): the model does not choose the direction; it filters the trigger's events.

The question: on intraday data that no test has read, do the events the model accepts make money
after costs, and more than all of the trigger's events taken without the model?

## Disclosure

- **D, 2019-01-02..2022-12-30.** 1-minute bars of the 16 stocks, SMH, SOXX, QQQ and SPY are cached
  and were read by H1: descriptive cross-correlations (Stage A) and a registered family of 1,632
  regressions, of which 399 could be fitted in the decision version (Stage B,
  `docs/research/LEAD_LAG_RESEARCH_RESULTS.md`). H5 develops on D.
- **V, 2023-01-03..2024-11-12.** No intraday bar of V has been fetched or read by this project:
  the 5-minute cache starts 2024-11-13. V's daily bars were read by earlier daily strategies, so
  V's broad daily outcomes are known. H5 uses V's 1-minute bars once, as its test. After that, V
  is spent: H3 and H4, which have no committed spec, can then be confirmed only on forward data.
- **E, 2024-11-13..2026-11-13.** 5-minute bars were read by `intraday_v1`, `intraday_dip_v1`,
  `orb_inplay_v1`, `closing_momentum_v2` and others. H5 does not use E.
- H5 is a new hypothesis with its own test family. It is not a change to H1: it uses no lead-lag
  relation, factor regression or H1 selection, so the lead-lag plan's rule against widening H1
  after its null result does not apply.
- The universe is today's 16 stocks, so every result is survivorship-biased.
- One trigger, one feature set, one model with fixed settings, one threshold chosen on D by the
  rule below. Every other variant is a new spec.

## Clock, bars and scales

- All times are America/New_York. The XNYS calendar (`TradingCalendar`, early closes included)
  defines sessions; `open` and `close` are each session's open and close times.
- Data: Alpaca SIP 1-minute bars, split-adjusted, regular session, with the H1 plan's fetch,
  manifest and validation (placeholder rule, duplicate and range checks, no forward fill, halt
  report). A 1-minute bar stamped `t` covers `[t, t + 1 min)` and is known at `t + 1 min`.
- **5-minute bins** are aligned to the session open: bin `k` covers `[open + 5k, open + 5k + 5)`.
  A bin is complete when all five of its 1-minute bars exist. Its open is the first minute's
  open, its close `c_k` the last minute's close, its high and low the extremes of the minutes,
  its volume `v_k` the sum. Bin `k` is known at `open + 5(k + 1)`, its end time.
- **Bin return** `r_k = ln(c_k / c_{k-1})` for `k >= 1` when bins `k - 1` and `k` are complete; it
  never crosses a session boundary.
- **sigma** for a symbol (or for the sector factor below) on session `d`: the sample standard
  deviation (ddof 1) of all valid bin returns of that symbol in the 20 calendar sessions before
  `d`, pooled. It exists only if at least 1,000 such returns exist and the value is finite and
  above 0. It is fixed for the whole of session `d`.
- **Session close price** `C_d` is the close of the last complete 1-minute bar of session `d`; a
  session whose last scheduled minute is missing has no `C_d`.
- **Daily scale** `s_d`: the sample standard deviation (ddof 1) of `ln(C_j / C_{j-1})` over the 20
  pairs of consecutive sessions ending at `d - 1` (sessions `d - 21` to `d - 1`); it exists only if
  all 21 closes exist and it is finite and above 0.
- **Warm-up:** the history above is read from the contiguous cache, so sessions at the start of D
  have no sigma until 20 sessions exist; the first sessions of V use the last D sessions as their
  history, and later V sessions use earlier V sessions. History is causal, never refit.

## Trigger (long only, causal)

For each stock and each bin `k` whose end time is at least 09:45 (`k >= 2`) and at most the
earlier of 15:00 and `close - 10 min` (12:50 on a 13:00 early close), so that the entry minute
always starts before the last minute ends (F-531):

- the stock's sigma exists for the session, bins `k - 1` and `k` are complete, and
  `r_k >= 2 * sigma`;
- `c_k > VWAP_k`, where `VWAP_k` = sum over the session's existing minutes up to the end of bin
  `k` of `((high + low + close) / 3) * volume`, divided by the sum of their volumes (no VWAP if the
  volume sum is 0);
- no trigger in the same stock in bins `k - 5` to `k - 1`.

A trigger is decided at the bin's end from data known then. Later missing bars never remove it
(F-511): they can only make its outcome unscorable, which is counted.

## Trade, outcome and R

- **Entry minute:** the 1-minute bar starting at the trigger bin's end time. If that bar is
  missing, the event is **unfillable** (no later minute is used).
- Entry reference `P = open` of the entry minute; per-side cost `c` (10 bps decision, 20 bps
  stress); risk unit `u = sigma * sqrt(6)`; stop `S = P * exp(-u)`; target `T = P * exp(1.5 * u)`.
- **Last minute:** the earlier of the minute starting at entry + 59 min (a 60-minute hold) and the
  minute ending at `close - 5 min` (15:55 on a normal day, earlier on an early close).
- **Path, minute by minute from the entry minute to the last minute:** if any minute in that range
  is missing, the event is **unscorable**. Otherwise, at each minute, in this order: after the
  entry minute, an open at or below `S` exits at that open, and an open at or above `T` exits at
  that open; then a low at or below `S` exits at `S`; then a high at or above `T` exits at `T`
  (stop before target in the same minute). With no exit, the trade exits at the last minute's
  close. A barrier in the last minute takes precedence over the time exit.
- **R** `= (ln(X / P) - 2c) / u`, where `X` is the exit price (a fill-adjusted log return in
  units of `u`). Costs do not move the barriers.
- Label `y = 1` if R at the decision cost is above 0, else 0.
- **Overlaps:** every trigger event is scored on its own, including events whose holding periods
  overlap in the same stock; an earlier event or acceptance never affects a later event. The same
  holds for the unfiltered baseline.
- Unfillable and unscorable events are left out of training and of every mean, and counted by
  reason.

## Features (each computed at the trigger bin's end; NaN when its inputs do not exist)

With `sigma` the stock's sigma and `ln` natural log:

1. `ln(c_k / c_{k-1}) / sigma` (bins `k-1`, `k` complete).
2. `ln(c_k / c_{k-3}) / sigma` (bins `k-3`..`k` complete; NaN when `k < 3`).
3. `ln(c_k / c_{k-12}) / sigma` (bins `k-12`..`k` complete; NaN when `k < 12`).
4. `ln(c_k / VWAP_k) / sigma`.
5. `ln(c_k / H) / sigma`, `H` the highest 1-minute high of the session up to the end of bin `k`.
6. `ln(c_k / L) / sigma`, `L` the lowest 1-minute low likewise.
7. `ln(O_d / C_{d-1}) / s_d`, `O_d` the open of the session's first minute.
8. `v_k / m`, `m` the median of `v_k` (same bin index) over the sessions among the 20 before `d`
   in which that bin is complete; NaN if fewer than 10 such sessions or `m = 0`.
9. `V_k / M`, `V_k` the sum of all existing minute volumes of the session up to the end of bin
   `k`, `M` the median of the same quantity over the sessions among the 20 before `d` in which
   bins `0`..`k` are all complete; NaN if fewer than 10 or `M = 0`.
10. `5 * (k + 1)`, minutes from the open to the bin's end.
11. SMH `ln(c_k / c_{k-1})` over SMH's sigma (SMH bins `k-1`, `k` complete).
12. SMH `ln(c_k / c_{k-6})` over SMH's sigma (every SMH bin `k-6`..`k` complete; NaN when
   `k < 6`).
13. QQQ `ln(c_k / c_{k-6})` over QQQ's sigma (every QQQ bin `k-6`..`k` complete; NaN when
   `k < 6`).
14. Sector factor over 1 bin: the arithmetic mean of `ln(c_k / c_{k-1})` across the other 15
   stocks with both bins complete, if at least 12 of them qualify, divided by the factor's sigma.
   The factor's bin return series (for its sigma) is the same mean with the same 12-of-15 rule.
15. The same over 6 bins: the mean of `ln(c_k / c_{k-6})` across the other 15 stocks whose bins
   `k-6`..`k` are all complete, if at least 12 qualify, divided by the factor's sigma (NaN when
   `k < 6`). Every multi-bin window in this spec requires all of its bins (F-532).
16. `ln(C_{d-1} / C_{d-2}) / s_d`.
17. Number of triggers in the same stock earlier in the session.
18. Number of the 16 stocks with a trigger in bin `k` (triggers are found for all stocks first).

Features enter the model as float64 in the order 1 to 18. NaN is passed through (the model handles
missing values natively); there is no imputation, scaling or other preprocessing.

## Model

- scikit-learn `HistGradientBoostingClassifier`, version pinned in `uv.lock` by the engine PR
  (an optional `research` dependency group), with every argument given explicitly:
  `loss="log_loss"`, `learning_rate=0.05`, `max_iter=200`, `max_leaf_nodes=15`, `max_depth=None`,
  `min_samples_leaf=200`, `l2_regularization=1.0`, `max_features=1.0`, `max_bins=255`,
  `categorical_features=None`, `monotonic_cst=None`, `interaction_cst=None`, `warm_start=False`,
  `early_stopping=False`, `class_weight=None`, `random_state=20261130`. No sample weights.
- The score of an event is `predict_proba(X)[:, 1]` (probability of `y = 1`).
- A training set with one class only, or fewer than 1,000 labeled events, ends H5 as FAILED in
  development.

## Development on D

1. Engine first: an independent review of the engine and runner, with a future-poisoning test
   (changing any bar after a trigger's bin end changes neither the trigger nor its features) and a
   prefix test (a run cut at session `d` gives the same triggers and features up to `d`), before
   any D statistic is computed.
2. Walk-forward: train on 2019 (after warm-up) and predict 2020; train on 2019-2020 and predict
   2021; train on 2019-2021 and predict 2022. Labels of training events are known before the
   prediction year starts (60-minute holds end the same day).
3. Threshold: from {0.50, 0.55, 0.60, 0.65}, using the pooled out-of-fold predictions for
   2020-2022, the one with the highest pooled mean R at the decision cost among accepted scorable
   events, among thresholds with at least 300 such events; ties go to the lower threshold. If no
   threshold has 300 accepted scorable events with a mean R above 0, H5 is FAILED in development
   and V is not fetched.
4. The development report gives, for every fold and every threshold candidate: events, accepted,
   unfillable and unscorable counts, mean R at both costs, and the fold AUC.

## Freeze before V

One commit, before V's bars are fetched, records: the engine commit and its review, `uv.lock`, the
feature schema above, the D data manifest hashes, the final model trained on all scorable D events
from 2019-2022 (after warm-up) with its file SHA-256, the chosen threshold, and the development
report. V is then fetched, validated and scored once with that model. Nothing is retrained in V.

## Test on V (once; all gates required)

Every V trigger event is scored by the model before its outcome is looked at (its features never
depend on the outcome). **Selected** events are triggers with a score at or above the threshold;
**accepted** events are selected events that are scorable. All means are event-weighted pooled
means of R at the decision cost unless a gate names the stress cost.

- **V1:** at least 100 accepted events.
- **V2:** mean R at the decision cost above 0, and its one-sided 90% lower bound above 0. The
  bound: draw `N` sessions with replacement from all `N` V sessions (zero-event sessions included,
  one common draw for all stocks), compute the pooled mean of the drawn sessions' accepted events
  (a session drawn twice counts twice; a draw with no event scores 0), 10,000 draws with
  `numpy.random.default_rng(20261130)`, and take the 10th percentile (`numpy.percentile`, linear
  interpolation).
- **V3:** at the decision cost, mean R of accepted events above the mean R of all scorable V
  trigger events.
- **V4:** mean R of accepted events at the stress cost above 0.
- **V5:** at the decision cost, sum R of accepted events per session; remove the five sessions
  with the largest sums (ties: earlier date first); the pooled mean R at the decision cost of the
  remaining accepted events is above 0 (fails if none remain).
- **V6:** at most 5% of all V trigger events, and at most 5% of the selected events, are
  unfillable or unscorable, so missing data cannot quietly remove the model's choices (F-533).
  Selected, accepted, unfillable and unscorable counts are reported.

## Reporting (whatever the outcome)

Events, accepted, unfillable and unscorable counts with reasons; every gate value and the
bootstrap bound; at both costs: mean and median R and win rate (share of events with R above 0),
for accepted events and for all scorable trigger events, overall, by calendar year, by stock and
by the hour (ET) in which the trigger bin ends; the AUC of the model on all scorable V trigger
events (reported as undefined if one class); permutation importance of each feature for the 2022
fold model on the 2022 out-of-fold events (`sklearn.inspection.permutation_importance`,
`scoring="roc_auc"`, `n_repeats=10`, `random_state=20261130`), descriptive only; the commands and
the SHA-256 of every input manifest, the model and every report.

## If it passes

A pass is not yet a strategy. Next, each in its own PR: a strategy spec (sizing under the unchanged
`5k` profile, the flatten at `close - 5 min`, at most one position per stock at a time), a frozen
forward SIM ledger of 120 sessions that scores live bars with the frozen model through the SIM
loop, with its pass rule fixed before it starts, and paper orders only after that ledger passes and
the owner decides. Live trading stays prohibited.

## If it fails

Recorded as FAILED in the registry with every number above. The trigger, features, model settings
and threshold grid are not changed to rescue it.

## Change log

- 2026-11-30, before any data or statistic, after the pre-data review (Codex FAIL at `98c98b5`,
  F-511..F-530): causal triggers with retrospective scorability (F-511); exact bins, returns,
  sigma, VWAP and feature equations and history rules (F-512..F-518, F-525); entry, barrier, exit
  and R equations, overlap and missing-minute rules (F-519..F-523); fully specified model
  (F-524); freeze list and engine review before D (F-526); bootstrap and V5 definitions
  (F-527, F-528); disclosure and reporting (F-529, F-530).
- 2026-11-30, before any data or statistic, after the re-review (Codex FAIL at `5a5a401`,
  F-531..F-534): trigger window ends at the earlier of 15:00 and `close - 10 min` (F-531); every
  multi-bin window requires all its bins, including the ETF and sector features (F-532);
  selected events defined before scorability, and V6 covers them (F-533); V3 and V5 at the
  decision cost (F-534).
- 2026-11-30, **after the first development run stopped on a defect and before any outcome
  statistic was computed or read**: the first fold could not be fitted because features 14 and 15
  (the sector factor) have no finite value in any 2019 event. Their frozen definition needs 12 of
  the other 15 stocks to have complete bins, which thinly traded names (and VRT, listed in 2020)
  rarely give. What was computed and what was looked at, precisely (F-603): building the event
  table computes each trigger's outcome, R and label, so the stopped run and one debug run (which
  saved that table to a local file to reproduce the error) both computed per-event outcomes. No
  aggregate of them (mean or median R, win rate, AUC, any threshold summary) was computed,
  printed or inspected. What was looked at: event counts per year (2019: 2,052; 2020: 2,423;
  2021: 2,194; 2022: 2,746), counts by status (8,485 scorable, 914 unscorable, 16 unfillable;
  1,881 scorable in 2019), and the share of missing values per feature and year (features 14 and
  15: 2019 100% for both; 2020 90% and 95%; 2021 100%; 2022 88% and 94%). Amendment: a feature with no finite value in a training set is
  passed as the constant 0 for that fit. A constant gives the model nothing to split on, so this
  is the same as leaving the feature out of that fit; inputs at prediction are unchanged, and the
  development report lists the features this applied to in each fit. Features 14 and 15 keep
  their frozen definition. Results are reported under this version only, because the original
  version cannot run.
