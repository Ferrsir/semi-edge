# Price-only collection: implementation freeze

2026-12-04, #255. Resolves the open implementation choices in
`strategy_collection_meta_v1.md` before any new collection counts, labels,
combined returns or fit. This is a new exploratory selector experiment; failed
dip/trend studies remain failed and all reused history remains development.
No order capability, operational strategy admission or confirmation starts here.

## Registry and sample

Freeze three research members at the source/spec identities in the implementation
manifest, before reading the cache. Unknown/changed identities refuse the run:

| Identity | Universe | Causal base entry / native exit |
|---|---|---|
| core_exposure_v1 | SPY, QQQ, IWM | Existing SMA200/Wilder ATR14 signal; native baseline stop, target, trailing and trend exit |
| dip_v1:S1 | Original U16 from config/universe.yaml | Existing S1 signal/rank; fixed 2-ATR stop, bounce/time exits |
| trend_v1:T1 | Original U80 = U16 plus the fixed64 added names | Existing weekly T1 ranks, regime filter, trailing stop and 120-session exit |

Read only existing approved Alpaca SIP, split-adjusted daily caches, price returns
without dividends. No new acquisition, no mixing dividend-adjusted ETF files and
no expansion to X60/Y60 or a different dip universe after counts. Use XNYS sessions
2016-01-04 through 2026-11-13 inclusive. Preserve missing/placeholder bars as missing.
Core's newer isolated snapshot is not spliced into the older common stock period.
Missing core files/history in that common cache is an explicit coverage blocker;
never substitute the newer snapshot or silently drop a required core symbol.
Warm-up uses only earlier bars inside this interval; insufficient history excludes
the candidate with a reason, never a shorter indicator or backfill.

Quarterly development evaluation starts 2019-01-01 New York midnight and ends
2026-11-14 New York midnight (exclusive), including the partial final quarter.
No historic period is confirmation. Report coverage per member and quarter before
any fit. Preliminary causal signal counts are only upper bounds on usable labels;
they cannot be advertised as meeting class/minimum/fill requirements.

## Executable research-counterfactual labels

Audit frozen signal/exit implementations first. Do not reuse legacy portfolio
fill-time resizing. Each candidate is an independent USD5000 account, whole shares,
the unchanged 1% risk/25% allocation budget and ADR-019 full-size next-open price
cap. Quantity is fixed at decision close. An unaffordable/over-cap fill expires;
never resize at the observed open. Costs are10bps/side and separate20bps stress,
zero fees: the 10/20 bps is adverse fill-price slippage, not an additional fee.
The base label is (net PnL at 10 bps per side > 0); 20 bps outcomes are separate
stress diagnostics and never replace the training classes. Net PnL includes
adverse fill costs once. Gross, fee, slippage,
net cashflows and exact cost artifact identity must reconcile independently.

Native stop/target/trailing/bounce/trend/time rules remain member-specific. Stop
first on daily-bar ties, gap exits use the open, trailing updates apply only from
the next session. Preserve dip's invalid-entry cancellation and baseline's
entry-through-level recovery. Missing required held bars or exit prices makes a
counterfactual unscorable; no stale marks, invented fills or favourable exits.
End-of-data open trades are right-censored, not losing/winning/zero labels.
An entry with no next session in the frozen data is `unfillable_end_of_data`,
also censored and unlabeled; it is not an over-cap expiry or zero-return trade.
Only a completed filled round-trip can have a Boolean label; ties are class0.
Outcome availability is conservatively exit-session close+15minutes, even for an
open/intrabar exit. A label's decision must match the original candidate exactly.

These are mechanical research counterfactuals, not actual account fills or proof
of risk admission. The original stock studies' explicit earnings-blackout waiver
is retained and labelled `research_earnings_waiver`; historical earnings were not
verified. No code may turn that waiver into `verified=True`, bypass R16 in any
order/risk path, or imply paper eligibility. ETF treatment stays ADR-020. Shared
accounts later require the existing independent manager and actual gate evidence;
one research budget per isolated label does not create portfolio capacity.

Before ledger use, canonical identities use the approved universe symbol exactly.
Only explicitly registered aliases (e.g. BRK.B/BRK-B) may map to one identity; no
punctuation stripping or guessed aliases. Freeze the alias table/hash and reject
collisions, unknowns, duplicate identities and conflicting source versions.

## Information and fitting clocks

Decision/features: completed decision close+15minutes. Earliest execution is the
next XNYS open. Record the earliest actual input clock, including the full200-close
SMA and Wilder ATR initialization history; do not replace an expanding Wilder
initialization with a shorter finite information window. Future bars may affect
labels only, never the decision, feature vector or predeclared cap.

At NY quarter-start fit time, use exactly the preceding three calendar years of
decisions, [quarter_start minus3calendar years, embargo_cutoff). Warm-up can
reduce usable coverage in early folds; report that loss explicitly. The embargo
cutoff is the open of the20th prior XNYS session. Exclude
decisions, outcomes or label availability at/after that cutoff; require outcome
availability strictly before cutoff. Purge any train information/outcome interval
overlapping the evaluation decision period [quarter_start, fold_end). Shared
strictly past price-history inputs alone are not a train/test label overlap;
otherwise an expanding Wilder initialization would purge every historical row.
This follows the parent's evaluation-interval rule; no unseen label is admitted.
Here fold_end=min(next NY quarter start, final evaluation boundary), including
the exact truncated final quarter. Report unavailable-outcome counts per member
so the preferential availability of short-duration labels remains visible.
Report each
reason and the exact used training IDs. Fit itself sees no future class, PnL or
future censoring disposition. As-of reports count pending/unobservable candidates
per member using only known decision/availability clocks, not eventual classes.

The seven numeric features and identity are exactly those in the parent protocol,
not the peer-earnings feature vector. Fixed L2 logistic C=1, no class balancing,
lbfgs/tolerance1e-8/max_iter1000/seed20261203, locked sklearn, threshold>=0.55.
Fit StandardScaler only on training rows; zero-variance numeric columns use scale1.
Identity columns are fixed in registry order. Reject nonfinite transformed inputs,
coefficients/intercept/decision scores or probabilities. Dependency/runtime failure
is an environment failure, not a reportable all-cash strategy. Convergence warnings
produce explicit abstention without changing solver, iterations or threshold.

Member handling is fixed now, before counts: a member with fewer than100 usable
training labels is excluded from that fold's fitted pool and every evaluation
candidate of that member abstains. Record it; keep its candidates in all applicable
unfiltered/static comparators. Do not select members by profitability. Remaining
included members each require100 labels, the pool requires1000 and100 of each class.
If those pooled minima fail, the whole fitted pool abstains. Never shorten the
window, lower these minima or widen a universe after measuring coverage.

Model artifacts bind registry/spec/code/input/cost/calendar/runtime identities,
training IDs/clocks and included/excluded members. They are valid only for their
declared NY quarter, truncated at a separately declared final boundary. Missing,
mismatched, expired or later-trained artifacts abstain; no nearest-artifact fallback.

## Controls and later confirmation

Before a real fit, deterministic synthetic controls must pass: a planted balanced
training signal (at least1200 examples, at least100/member) yields at least95%
correct threshold decisions on a separate balanced synthetic evaluation set;
independently seeded shuffled labels yield evaluation accuracy at most60% on2000
balanced synthetic cases. Use seed20261203 for planted and20261204 for null.
Neither control adjusts a real threshold or selects among models. Future poisoning,
prefix invariance, late-label/overlap/embargo boundaries, constant features, failed
dependency, unconverged/invalid scores, member exclusion and real-fit-to-report
synthetic paths also need regressions. Control failure blocks real fitting.

Historical account comparisons remain exploratory, with all parent comparators and
once-only data expenses. No account curve may be manufactured from event returns.
Shared replay must bind original population and regenerated executable outcomes;
source hashes establish consistency, not vendor truth or rights.

A future confirmation needs a separate reviewed exact-input/model/code freeze.
Start is the first complete XNYS session strictly after that freeze and after every
inspected session. End is exactly its120th session, including start as session1.
Evaluate marked account equity there without extending for unfinished trades;
only completed filtered round-trips within the window count toward150 trades.
Fewer than150 completed trades means INCONCLUSIVE. The fixed paired20-session moving-block
bootstrap uses10000 draws/seed20261203 and the5th percentile one-sided lower bound;
sample whole aligned session blocks across all arms, never independent trade rows.
All parent gates remain, with no calendar extension, reset or refit based on results.

## Delivery gates

This protocol resolves choices, not implementation readiness. First review/merge
the freeze, then audit/build native adapters using synthetic fixtures, then commit
and review a source-bound coverage runner before reading actual counts/labels.
Measure coverage first; train only when protocol, controls, adapters, provenance
and sample minima all pass. Preserve every abstention and incomplete result. A
coverage report or source snapshot is never a real-input approval or strategy PASS.

Pre-implementation review clarification (F-1146): explicitly fix 10 bps net labels
versus separately reported 20 bps stress, zero-fee/adverse-price cost attribution,
censored final-session entries and the truncated fold boundary before coverage.
No actual count, label, model or return preceded these clarifications.
