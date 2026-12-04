# Strategy collection and meta-filter: prospective research protocol v1

2026-12-03, issue #234. **RESEARCH PROPOSAL, before any combined-strategy result.**
This document defines the experiment and implementation boundaries. It authorizes neither
paper orders nor a test-window run. The existing paper-only, risk and data-source rules apply.

## Hypothesis and scope

The owner proposes a library of frozen strategies, with data-dependent selection. The new
hypothesis is that a filter using information available at the decision can improve the
combined portfolio after costs, relative to executing the same eligible base signals without
the filter. The selector is a new strategy with its own trial history and validation burden.

Version 1 studies daily decisions only. Intraday and order-book candidates need separate
protocols because their information clocks, fill uncertainty and data costs differ. The frozen
initial research collection is `core_exposure_v1`, `dip_v1` S1, and `trend_v1` T1 at their
committed versions. Their native exits remain unchanged. No candidate parameter is fitted.
Implementations must be audited against their specs before producing the common event ledger.

The dip/trend studies have already failed their original tests. Reusing them is exploratory
development of a new combined hypothesis; it does not erase their failed records or make
historical holdouts fresh again. The core baseline is an engineering benchmark, with no alpha
claim. No member is automatically eligible for operational SIM or PAPER merely by appearing in
the research collection. Enabling an operational member requires its separately recorded gate.

## Architecture and independent controls

`versioned registry -> base signals -> data/execution eligibility -> meta-filter -> allocation
-> independent risk manager -> order/state pipeline`

- Registry keys include strategy/version, source commit, spec hash, universe hash, information
  cadence, native exit policy, costs and research/operational status. Unknown IDs fail closed.
- Data/execution eligibility rejects stale or incomplete required data, unsupported symbols,
  invalid levels and unmodelled trading conditions. It never substitutes another feed.
- The meta-filter may accept or reject an eligible entry; it cannot invent an entry, increase
  approved risk, move a protective stop down, override a halt or delay an existing exit.
- Portfolio allocation deduplicates the same symbol, applies a fixed predeclared priority
  `(core_exposure_v1, dip_v1 S1, trend_v1 T1; symbol)` on conflicting entries, includes pending
  orders and aggregates exposure across all members. Strategy sleeves do not each get a fresh
  account risk budget. One account, one independent risk manager, unchanged ceilings.
- Rejected signals and periods with no trade remain in the ledger. Abstaining from all entries
  is valid; missing model/features, expired artifacts or inadequate training coverage abstain.
- Stops, targets and exit recovery operate independently of the entry filter.

## Event ledger and target

One row per base entry candidate, before filtering or allocation. Keep stable event ID,
strategy/version, symbol, decision timestamp, earliest submission time, feature cutoff, native
entry/stop/target/exit, eligibility/rejection reasons and outcome-end timestamp. Every computed
feature has a source/version and maximum input timestamp. Values observed after the cutoff,
including the eventual opening fill, may not become decision features.

The target is whether the candidate's standalone trade has strictly positive **net** realized
PnL at its native exit, after the frozen execution/cost model. A tie is class 0. Unfillable or
unscorable outcomes are recorded, excluded from model fitting, and counted by strategy and
reason. Portfolio-level effects are measured by the replay, not manufactured as event labels.
The standalone counterfactual must use executable ADR-019 price caps, whole shares and native
exits; the unresolved legacy post-fill resizing model is not an acceptable target generator.

Features fixed for v1: strategy identity, SPY 20-session return, SPY close/SMA200 minus one,
SPY 20-session realized daily-return volatility, candidate ATR14/close, candidate 20-session
return, candidate close/SMA200 minus one, and candidate 20-session return minus SPY's.
All rolling inputs end at the completed decision close. No earnings surprise, revised
fundamental, future realized volatility, in-sample strategy Sharpe or future spread is included.
Undefined required features reject that candidate; no backfill or whole-sample imputation.

## Fixed model and chronological evaluation

Use one pooled L2 logistic regression, `C=1`, deterministic solver/settings pinned in the
implementation preregistration, with strategy one-hot encoding and continuous-feature
standardization fitted on training data only. No class rebalancing that changes the probability
interpretation. Accept when estimated probability of a positive net trade is at least 0.55.
Threshold, features, priority and model family are fixed before outcomes. There is no grid of
alternate filters in v1. Any calibration/model change is a new counted trial, not a repair to
an unfavourable result.

Historical development uses trailing three-calendar-year training windows followed by one
calendar quarter of out-of-sample decisions, rolling quarterly. Fit only labels whose native
exits were observable before the fit cutoff. Purge every training event whose information/label
interval intersects the evaluation interval, and embargo 20 XNYS sessions at each boundary;
longer native label spans extend the purge. Concurrent stock/strategy events are not independent
observations. Report performance by calendar blocks and use paired session-block resampling.

Fit requires at least 1,000 valid training events, 100 of each class and 100 for each included
strategy. If insufficient, that fold abstains and is reported as insufficient evidence. Do not
shorten the window or lower minimums after seeing counts/outcomes. If later selecting models
or thresholds, use an additional inner chronological training/validation split; never select
on the outer evaluation folds. Test a deliberately shuffled-label/null control and a synthetic
planted-signal control to detect leakage and a pipeline incapable of detecting a known signal.

All previously inspected historical periods are development, even when presented as
walk-forward out-of-sample for model fitting. They are not an untouched research confirmation.
Report fold counts, coverage, rejected/missing observations and all trials, including failures.

## Comparisons and proposed gates

Run identical account capital, universe, sessions and executable fills for: cash; each base
strategy; the frozen priority portfolio without filtering; equal risk-budget sleeves subject to
the same aggregate ceilings; and the filtered portfolio. Include a market-exposure baseline.
Report net account return, drawdown, turnover, gross exposure, transaction costs, trade counts,
and incremental return relative to each comparator. Report lower exposure separately so a
filter is not credited with skill merely for holding cash during this particular sample.

The decision slippage is 10 bps per side, with 20 bps stress; fees follow the fixed existing
backtest settings. Report separately the available quote-derived cost sensitivity after its
own provenance review. Never replace a conservative cost assumption with a favourable one
after a strategy fails. Vendor/software expenses are an additional account-level expense line,
not spread/slippage and not deducted a second time from each trade.

For a **future** confirmation, the proposed simultaneous criteria are: at least 120 completed
XNYS sessions and 150 completed filtered trades; positive account net PnL after data expense;
positive paired incremental session return against the unfiltered portfolio with one-sided
95% lower bound above zero (10,000 paired 20-session block-bootstrap draws, seed 20261203);
nonnegative incremental net result under 20 bps stress; at most 5% unscorable candidate outcomes;
and no risk/order/recovery invariant breach. Report all comparator results, including the
strongest static base. If the trade minimum is missed at session 120, conclude INCONCLUSIVE;
there is no discretionary extension or switching confirmation end dates.

These are prospective proposed research gates, not a new approved trading rule. Before the
future ledger starts, a separately reviewed freeze must record exact model artifact/training
cutoff, strategy commits, universe membership, data manifest, expense assumption, bootstrap
implementation, start/end session and all comparator definitions. Start cannot precede that
freeze or use any session already inspected. The first possible uninspected calendar session
after this proposal is 2026-12-04; actual confirmation starts only after the prerequisites pass.

## Delivery sequence and stop conditions

1. Review this protocol; implement the immutable registry/common event schema and leakage tests.
2. Complete executable daily baseline and ADR-019-compatible outcome adapters for each member.
3. Build the purged fold generator, deterministic fitter, unfiltered comparators and controls.
4. Commit/review engine and manifests before the exploratory historical run; report every fold.
5. If engineering and exploratory evidence justify continuing, freeze the prospective ledger.
6. Complete restart-safe SIM execution and the frozen forward test before an owner paper decision.

Stop for data contamination, implementation mismatch or insufficient sample. Do not fit a
selector to the surviving high-return windows of failed strategies, resample the same used
holdout as new evidence, or send unreviewed model outputs to order code.

## Research basis

- Lopez de Prado, [meta-labeling, purging and embargo](https://www.quantresearch.org/Innovations.htm):
  a secondary decision on primary bets and methods for overlapping-label leakage.
- Bailey et al., [Probability of Backtest Overfitting](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2326253).
- Bailey and Lopez de Prado, [Deflated Sharpe Ratio](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551).

The design choices and gates above are SEMI-EDGE proposals, not performance claims from those papers.
