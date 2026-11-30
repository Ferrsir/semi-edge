# Specification: H4b, a machine-learning filter for intraday dips in semiconductor stocks

Status: **PROPOSED 2026-11-30, before any H4b statistic and before any bar of the validation block
V has been fetched.** Every rule below is fixed by the commit that merges this file (ground rule
3). A later change needs a dated change-log entry, a reason, and results under both versions.

## Why this test exists

The owner asked (2026-11-30) to buy dips when other tech stocks begin going up, to let a model say
which dips to take, to exit on price rather than a fixed time, and to aim for a model AUC of about
0.55. This is the lead-lag plan's H4 idea (oversold recovery with a sector turn) tested at minute
scale. The daily version is not testable with a model: the `dip_v1` oversold condition, followed by
a next-morning sector turn, occurred only 169 times in 2019-2022 (counts only, see Disclosure).
H4b uses the intraday dip, which occurs often enough to train on.

H4b is H5's design mirrored: H5 bought sharp 5-minute jumps above VWAP; H4b buys sharp 5-minute
drops below VWAP, with the sector's behaviour as model inputs, a profit target, a stop and a
maximum hold to the next session's close.

## Disclosure

- **D, 2019-01-02..2022-12-30.** 1-minute bars of the 16 stocks, SMH, SOXX, QQQ and SPY were read
  by H1 (descriptive statistics and regressions) and by H5 (up-jump triggers, their features and
  outcomes, aggregated; FAILED in development, `docs/results/h5_ml_filter.md`). H5's 18 features
  include SMH, QQQ and sector-factor returns, and their permutation importance on up-jumps is
  known (small). H4b develops on D.
- **H5's results shaped this design.** H5's failure on up-jumps (aggregate outcomes and small
  feature importances) came before the owner's idea of buying dips and holding to a price target,
  and before this design. H4b is therefore not an independent hypothesis: it is a new test,
  chosen with H5's results known, whose rules are fixed here before any H4b outcome is computed.
- Before this spec, to check that the design can be trained, two counts were computed on D, with
  no return, label or outcome: the `dip_v1` S1 condition (RSI2 < 10, stock and SMH above their
  50-session averages) fired 362 times, 169 with a next-morning sector turn by 12:00; and the H4b
  trigger below fired 10,317 times (2019 2,276; 2020 2,726; 2021 2,401; 2022 2,914). The low first
  count is why the daily version was dropped and the intraday trigger chosen. The exact scripts,
  the definition of the sector turn, code identity, inputs and command are in
  `docs/research/evidence/h4b-feasibility.md`. Only the printed counts were inspected.
- **V, 2023-01-03..2024-11-12.** No intraday bar of V has been fetched or read (H5 stopped before
  V). V's daily bars were read by earlier daily strategies. H4b uses V's 1-minute bars once. After
  that, V is spent for intraday tests.
- The universe is today's 16 stocks, so results are survivorship-biased.
- One trigger, H5's feature set, H5's model settings, four thresholds, one hold rule.

## Everything inherited from H5

Unless this file says otherwise, every definition and rule of `docs/specifications/h5_ml_filter.md`
(as amended by its change log) applies unchanged: data, validation, clock, 5-minute bins, bin
returns, `sigma`, session close, daily scale, warm-up, VWAP, the 18 features and their NaN rules,
the model and its settings, the empty-feature rule, the training failure rules, the walk-forward
folds, the selection of every trigger before outcomes in V, the freeze, the separate V cache, and
the reporting list.

**Features 17 and 18 count H4b's own dip triggers** (defined below), never H5's up-jump
triggers: 17 is the number of H4b triggers in the same stock earlier in the session, and 18 is the
number of the 16 stocks with an H4b trigger in bin `k` (all stocks' triggers found first).

## Trigger (long only, decided at the bin's end)

For each stock and each bin `k` whose end time is at least 09:45 and at most the earlier of 15:00
and `close - 10 min` (H5's window):

- the stock's `sigma` exists, bins `k - 1` and `k` are complete, and `r_k <= -2 * sigma`;
- `c_k < VWAP_k`;
- no trigger in the same stock in bins `k - 5` to `k - 1`.

## Trade, outcome and R

- **Entry** as H5: the open `P` of the 1-minute bar starting at the trigger bin's end; unfillable if
  that bar is missing. `u = sigma * sqrt(6)`; stop `S = P * exp(-u)`; target `T = P * exp(1.5 * u)`.
- **Hold window:** from the entry minute to the **last minute**, the minute that ends at
  `close - 5 min` of the **next session** (`d + 1`). The window covers the rest of session `d` and
  all of session `d + 1` up to that minute; the overnight gap is not a missing minute.
- **Status, the first that applies:** **incomplete** if session `d + 1` is after the last fetched
  session; **unfillable** if the entry bar is missing; **unscorable** if any scheduled minute of the
  hold window is missing; else **ok**.
- **Path:** H5's rules, minute by minute over the hold window: after the entry minute, an open at
  or below `S` exits at that open and an open at or above `T` exits at that open (this includes the
  first minute of session `d + 1`, so an overnight gap through a barrier fills at that open); then
  a low at or below `S` exits at `S`; then a high at or above `T` exits at `T`; stop before target
  in the same minute. With no exit, the trade exits at the last minute's close.
- **R** `= (ln(X / P) - 2c) / u`, `c` = 10 bps per side (decision) and 20 bps (stress); label
  `y = 1` if R at the decision cost is above 0. Every trigger is scored on its own; holds may
  overlap.
- **Label availability:** a D event is usable in development only if its session `d + 1` is on or
  before 2022-12-30; within D, a fold's training set holds only events whose session `d + 1` is
  before the first session of its prediction year. Events left out are counted.

## Development (owner's AUC target)

H5's walk-forward (train 2019 → predict 2020; 2019-2020 → 2021; 2019-2021 → 2022) and threshold
rule (from {0.50, 0.55, 0.60, 0.65}, the highest pooled out-of-fold mean R among thresholds with at
least 300 accepted events; ties go lower). **Development passes only if both hold:**

- **D1:** the pooled out-of-fold AUC (2020-2022 scorable events, one AUC on all of them) is at
  least 0.55;
- **D2:** the chosen threshold's pooled mean R at the decision cost is above 0.

Otherwise H4b is FAILED in development and V is not fetched. An engine review with
future-poisoning, prefix and label-boundary tests comes before any D statistic.

## Test on V (once)

Every V trigger is scored before any outcome; selected = score at or above the threshold;
accepted = selected and ok; incomplete events are left out and counted. All means are pooled at
the decision cost unless named.

**Session of an event:** each event belongs, with its whole R, to its **trigger session** `d`,
even though it exits in session `d + 1`. This rule fixes bootstrap membership (an event is drawn
whenever its trigger session is drawn, once per draw of that session), and the session sums of Y5.

- **Y1:** at least 100 accepted events.
- **Y2:** mean R above 0, and its one-sided 90% lower bound above 0, from a moving-block bootstrap
  over V sessions in calendar order (blocks of 5 sessions; blocks keep the dependence between
neighbouring sessions inside a block, while block boundaries still break some of it; block
  starts uniform over the `N - 4` possible; `ceil(N / 5)` blocks cut to `N` sessions; one common
  draw for all stocks; pooled mean per draw, 0 if no event; 10,000 draws;
  `numpy.random.default_rng(20261130)`; the 10th percentile, linear interpolation).
- **Y3:** mean R of accepted events above the mean of all ok V triggers.
- **Y4:** mean R at the stress cost above 0.
- **Y5:** with every V session ranked by the sum of the accepted R of events triggered in it (zero
  sums included, ties to the earlier date), the mean of accepted events outside the top five sessions is above 0.
- **Y6:** at most 5% of all V triggers, and at most 5% of selected ones, are unfillable or
  unscorable (incomplete left out).
- Also reported: the V AUC on all ok triggers (descriptive; the owner's 0.55 target applies to
  development).

H4b passes if Y1 to Y6 all hold.

## If it passes / if it fails

A pass leads, each in its own PR, to a strategy spec under the unchanged `5k` profile, a frozen
forward SIM ledger of 120 sessions with its pass rule fixed first, and paper orders only after it
passes and the owner decides. Live trading stays prohibited. A failure is recorded with every
number above; nothing is changed to rescue it.

## Change log

- 2026-11-30, before merge and before any H4b statistic (Codex pre-data review at 860d951,
  F-881..F-885): features 17-18 count H4b's own triggers; events belong to their trigger session
  for Y2 and Y5, and the block wording is corrected; H5's influence on the design is disclosed;
  the feasibility counts are made reproducible in `docs/research/evidence/h4b-feasibility.md`;
  H4b is registered in `docs/research/STRATEGY_REGISTRY.md`.
