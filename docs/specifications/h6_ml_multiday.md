# Specification: H6, a machine-learning filter for multi-day holds on unseen stocks

Status: **PROPOSED 2026-11-30, before any bar of its universe has been fetched and before any H6
statistic.** Every rule below is fixed by the commit that merges this file (ground rule 3). A
later change needs a dated change-log entry, a reason, and results under both versions.

## Why this test exists

On 2026-11-30 the owner asked whether holding for a few days could earn a larger margin than day
trading, and asked for it to be tested. Costs argue that it can: a round trip costs a fixed
amount (about 0.2% here), while a stock's typical move grows roughly with the square root of the
holding time, so the same cost is a smaller share of a longer hold's move. (An illustration, not
a measurement of this universe, whose bars have not been read: for a stock with 2% daily
volatility, a typical 5-day move is about 4.5%, against about 2% for one day.) H6 asks the H5 question over days instead of minutes: a simple daily trigger fires
often, a trained model decides which events to take, and each accepted trade is held for a fixed
number of sessions. The holding periods are fixed here, not chosen from results.

## Disclosure

- **Universe: 60 US large caps this project has never fetched or read**, chosen 2026-11-30 from
  industrials, materials, consumer, health care, utilities, real estate and energy, excluding
  every symbol in U80, X60, Y60, the H1/H5 universe, the `xtrend_v1` ETFs and every cached file
  (213 symbols checked). The list (U60H) is fixed below. Every symbol has traded under the same
  ticker since before 2016 to the author's knowledge; the fetch is the check, and a symbol
  without bars on a needed session follows the missing-data rules below, it is never replaced.
- The universe is today's survivors, so results are survivorship-biased.
- SPY daily bars (2016-2026, split-adjusted) have been read by earlier tests; H6 uses SPY in two
  ways: as the market benchmark in its return measure, and as model inputs (features 12 to 14).
- Earlier daily strategies on other stocks (`swing_v1`, `trend_v1`, `dip_v1`) failed. H6's
  trigger is not one of their rules, and none of their data is used.
- The owner's question ("does holding longer pay more?") is answered by reporting all three
  holds, with a family-wise correction across them.

U60H: MMM EMR ETN ITW PH ROK DOV CMI PCAR NSC CSX UNP WM RSG GD NOC TRV SHW ECL APD NUE FCX NEM
VMC MLM CL KMB GIS HSY MDLZ STZ CLX SYY KR DG ROST TJX ORLY AZO YUM CMG MAR BDX SYK MDT BSX ZBH CI
HUM CVS MCK AEP EXC XEL SRE ED PSA O EOG VLO.

## Data

- Alpaca SIP daily bars, split-adjusted (`adjustment=split`), 2015-01-02..2026-11-27, for U60H
  and SPY, fetched into a data directory of their own so no existing cache changes. The fetch
  writes a manifest (source, feed, adjustment, symbol, range, fetch time, rows, file SHA-256).
- Validation, committed before any statistic, with a fixed disposition for every failure
  (F-623), each counted per symbol: a row dated off the XNYS calendar is dropped; a date that
  appears more than once is missing (all its rows); a placeholder bar
  (`semiedge.data.quality.placeholder_mask`), a non-finite or non-positive open, high, low or
  close, a non-finite or negative volume, a high below the low, or an open or close outside
  `[low, high]` makes that session's bar missing. Nothing is repaired or chosen between.
- A missing session is missing: nothing is forward-filled. Dividends are not in split-adjusted
  bars; returns are price returns, stated as such in every report.
- **Blocks.** D: 2016-01-04..2022-12-30 (development; 2015 is warm-up history only).
  V: 2023-01-03..2026-11-27 (the one test).

## Daily quantities (session `d`, all from bars of sessions up to `d`)

- `C_d`, `O_d`, `H_d`, `L_d`, `V_d`: the session's close, open, high, low and volume.
- Daily log return `r_d = ln(C_d / C_{d-1})` when both closes exist.
- `s_d`: sample standard deviation (ddof 1) of `r_j` for the 60 sessions `d-59..d` when all 61
  closes exist and the value is finite and above 0; else undefined (F-624). It includes session
  `d`, which is known at the close of `d`. SPY's scale is defined the same way.
- `A_n(d)`: the mean of `C` over sessions `d-n+1..d` when all `n` closes exist.
- `MV_d`: the median of `V` over sessions `d-20..d-1` when all 20 exist and the median is above
  0 (the full-window rule, F-626).

## Trigger (long only, decided at the close of `d`)

All of, each input defined, including both `s_{d-1}` and `s_d` (F-631: `s_d` scales the outcome):
`r_d >= 2 * s_{d-1}` (a two-sigma up day against the previous 60-day
scale); `C_d > A_50(d)`; `V_d >= 1.5 * MV_d`; and no trigger in the same stock in sessions
`d-4..d-1`. An undefined input means no trigger that day.
A trigger exists or not from data up to the close of `d` only; later missing bars never remove
it, they only make its outcome unscorable (counted).

## Trades, outcomes and R

For each trigger and each hold `h` in {1, 3, 5} sessions, scored as three separate outcomes:

- Entry at the open of session `d+1`, `P = O_{d+1}`; exit at the close of session `d+h`,
  `X = C_{d+h}`.
- Each event gets exactly one status, the first that applies (F-632): **unfillable** if the
  stock's bar on `d+1` is missing; else **unscorable (stock)** if any of its bars from `d+2` to
  `d+h` is missing; else **unscorable (benchmark)** if SPY's bar on `d+1` or `d+h` is missing
  (F-625); else **ok**. W6 counts each event that is not ok exactly once; the three counts are
  also reported separately. No stop
  and no target: a time exit only (stated limitation: no protection inside the hold).
- Market-adjusted, cost-adjusted R: `R_h = (ln(X / P) - ln(SPY_X / SPY_P) - 2c) / (s_d * sqrt(h))`,
  with SPY's open of `d+1` and close of `d+h`; `c` = 10 bps per side (decision cost), 20 bps per
  side (stress). The SPY term removes the market's move, so a positive R means beating the
  index over the same days, not just riding it.
- Label for hold `h`: `y_h = 1` if `R_h` at the decision cost is above 0, else 0.
- Every trigger is scored independently; overlapping holds are allowed and never interact.

## Features (at the close of `d`; NaN when an input is undefined)

1. `r_d / s_{d-1}`
2. `ln(C_d / C_{d-5}) / (s_d * sqrt(5))`
3. `ln(C_d / C_{d-20}) / (s_d * sqrt(20))`
4. `ln(C_d / C_{d-60}) / (s_d * sqrt(60))`
5. `ln(C_d / A_20(d)) / s_d`
6. `ln(C_d / A_50(d)) / s_d`
7. `ln(C_d / A_200(d)) / s_d`
8. `ln(C_d / max(H_{d-251..d})) / s_d` (all 252 highs required)
9. `V_d / MV_d`
10. `ln(O_d / C_{d-1}) / s_{d-1}` (the gap into the trigger day)
11. `(C_d - L_d) / (H_d - L_d)` (where the close sits in the day's range; NaN if `H_d = L_d`)
12. SPY `r_d` over SPY's `s_d`
13. SPY `ln(C_d / C_{d-20})` over SPY's `s_d * sqrt(20)`
14. SPY `ln(C_d / A_200(d))` over SPY's `s_d`
15. Number of U60H stocks with a trigger on `d`.
16. Weekday of `d` (0 = Monday .. 4 = Friday).

Every multi-session window requires every bar in it. Features enter the model as float64 in this
order and NaN is passed through. A feature with no finite value in a training set is passed as
the constant 0 in that fit only (the rule of H5's change log, F-629): a constant offers no split,
so the fitted model never uses that feature, and the values passed at scoring are unchanged and
have no effect. Each fit reports the features this applied to.

## Model, development and freeze (one model per hold)

- The model, its fixed settings, the failure rules for small or single-class training sets, the
  scoring column and the NaN handling are those of H5 (`docs/specifications/h5_ml_filter.md`,
  "Model"), with the same pinned scikit-learn.
- **Label availability (F-621).** For hold `h`, a D event is usable anywhere in development
  (training, threshold choice, the final model) only if its exit session `d+h` is on or before
  2022-12-30; events of late 2022 whose exit falls in V are left out of development entirely and
  counted. V events are those triggered on or after 2023-01-03. Within D, a fold's training set
  holds only events whose exit session is before the first session of its prediction year.
- **Engine first (F-627).** Before any D statistic, an independent review of the engine and
  runner, with a future-poisoning test (changing any bar after the close of `d` changes neither
  the trigger on `d` nor its features), a prefix test (a run cut at session `d` gives the same
  triggers and features up to `d`), and a label-boundary test (no event whose exit is after a
  fold's or block's boundary is in that fold's training set or in development).
- For each hold separately: walk-forward on D, train on 2016-2018 and predict 2019; train on
  2016-2019 and predict 2020; 2016-2020 and 2021; 2016-2021 and 2022.
- Threshold per hold from {0.50, 0.55, 0.60, 0.65} on the pooled out-of-fold predictions for
  2019-2022: the highest pooled mean `R_h` among thresholds with at least 300 accepted scorable
  events; ties go lower.
- **Failure branches (F-628), per hold:** a training set with fewer than 1,000 labeled events or
  one class, no threshold with 300 accepted events, or a best mean `R_h` not above 0, makes that
  hold FAILED in development; it gets no final model and no threshold, and is reported as "not
  tested on V". The other holds continue. If all three fail, H6 is FAILED in development and no V
  statistic is computed (V's bars come in the same fetch as D's; they exist but are not used).
  The Bonferroni divisor stays 3 whatever happens.
- Development report: for every hold, fold and threshold, events, selected, accepted,
  unfillable, unscorable, mean and median `R_h` and win rate at both costs, fold AUC, and the
  permutation importance of the 2022-fold model (as H5).
- Freeze before any V statistic: one committed record with the engine commit, `uv.lock` hash,
  feature list, data manifest hashes, development report hash, and for each hold either its final
  model's hash (trained on all usable scorable D events of that hold) and threshold, or its
  development failure and reason. The V run verifies the
  record and the engine identity before reading any V bar, rebuilds each model from D and matches
  its hash, and scores every V trigger before any V outcome is computed.

## Test on V (once; per hold that passed development)

Selected events: V triggers with score at or above that hold's threshold. Accepted: selected and
scorable. All means are event-weighted pooled means at the decision cost unless named.

- **W1:** at least 100 accepted events.
- **W2:** mean `R_h` above 0, and its one-sided lower bound above 0 (F-622): each accepted
  event belongs to its trigger session; a moving-block bootstrap over the `N` V sessions in
  calendar order with blocks of 10 consecutive sessions (at least twice the longest hold, so
  overlapping holds stay together), block starts drawn uniformly from the `N - 9` possible
  starts, `ceil(N / 10)` blocks concatenated and cut to `N` sessions, one common draw for all
  stocks; the statistic is the pooled mean of the drawn sessions' accepted events (0 if none);
  10,000 draws with `numpy.random.default_rng(20261130)`; the bound is the `100 * 0.10 / 3`
  percentile (Bonferroni over the three holds), linear interpolation.
- **W3:** mean `R_h` of accepted events above the mean of all scorable V triggers.
- **W4:** mean `R_h` at the stress cost above 0.
- **W5:** remove the five V sessions with the largest sums of accepted `R_h` (every V session
  ranked, zero sums included, ties to the earlier date); the remaining pooled mean is above 0.
- **W6:** at most 5% of all V triggers, and at most 5% of selected ones, are unfillable or
  unscorable for that hold.

H6 passes for a hold that meets W1 to W6. Reported whatever the outcome, for every hold: counts,
gate values, the lower bound, mean and median R and win rate at both costs for accepted and all
events, by year, by stock and by weekday, V AUC, and the commands and hashes of every input.

## Change log

- 2026-11-30, before any data or statistic, after the pre-data review (Codex FAIL at `4ff843c`,
  F-621..F-630): label availability bounded by D's last session everywhere in development
  (F-621); block bootstrap for overlapping holds (F-622); a disposition for every validation
  failure (F-623); positive finite scales (F-624); benchmark-missing outcomes (F-625); full
  20-session volume window (F-626); engine review and poisoning, prefix and label-boundary tests
  before D (F-627); per-hold failure branches and the freeze for them (F-628); the empty-feature
  rule stated in full (F-629); cost illustration labelled as such (F-630).
- 2026-11-30, before any data or statistic, after the re-review (Codex FAIL at `c77e2ce`,
  F-631..F-633): the trigger also needs `s_d` (F-631); one status per event, counted once in W6
  (F-632); SPY's two uses disclosed (F-633).
- 2026-11-30, after the fetch and before any statistic: Alpaca's SIP daily history for these
  symbols starts on 2016-01-04, so the 2015 warm-up named under Data does not exist. All 61
  symbols (U60H and SPY) returned every one of the 2,742 sessions from 2016-01-04 to 2026-11-27;
  nothing else about the data was looked at. No rule changes: quantities that need more history
  (the 60-session scale, the 50- and 200-session averages, the 252-session high) are undefined
  until enough 2016 sessions exist, so triggers start in 2016 once their inputs are defined, and
  features that need longer windows are NaN until then. The folds, blocks and gates are
  unchanged.
- 2026-11-30, while building the engine and before any statistic: the spec did not say what
  happens to a V trigger whose exit session falls after 2026-11-27, the last fetched session
  (its bars are not missing; they do not exist yet). Such an event gets the status
  **incomplete**: it is left out of V's gates, including W6, and counted. This mirrors the D rule
  (events whose exit is after D's end are left out of development). At most the last 5 sessions'
  triggers are affected. Versions (F-698): this amended rule decides; the V report also gives
  W6 under the original text, where those events count as missing, so both versions are
  reported. Resolved before any statistic and without looking at any outcome.

## If it passes

A pass is not a strategy. Next, each in its own PR: a strategy spec under the unchanged `5k`
profile (position sizing, at most one position per stock, overnight risk stated), a frozen
forward SIM ledger of 120 sessions with its pass rule fixed first, and paper orders only after
it passes and the owner decides. Live trading stays prohibited.

## If it fails

Recorded as FAILED with every number above. Trigger, features, holds, model settings and the
threshold grid are not changed to rescue it.
