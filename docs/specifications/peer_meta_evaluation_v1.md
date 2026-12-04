# Peer meta-filter evaluation assembly

2026-12-04, #248, before any real peer model fit or return. This implements the
existing peer-filter contract without changing features, costs, horizon or gates.

The assembly receives immutable decisions and separately supplied executable
native-exit labels. Across a fixed interval of New York calendar quarters, it
fits each quarter using only earlier decisions with observable, purged labels.
Current-quarter labels are never passed to the fitter. Retain all decisions,
probabilities, abstentions, reasons and exact training IDs for each fold.

Use the same decision population for unfiltered, rules, sector-only and logistic
arms. Rules use surprise/reaction signs; sector uses sector-reaction sign; logistic
uses the frozen >=0.55 probability. An abstention rejects only the logistic entry;
it never deletes a decision from another comparator. No fit on a filtered subset,
shortened training window, lower minimum or changed model setting. Explicitly
purge any training information/label interval intersecting any evaluation decision's
information interval, even if a caller supplies history longer than 20 sessions.

Account results must come from separately reviewed replay adapters. This module
does not invent stops, resize fills, generate labels from event-relative returns,
execute trades, or synthesize account equity by summing overlapping event outcomes.
Historical price/feature/label adapters and their canonical validation remain gated.

Report account curves only when cash, matched SMH, existing ETF replay, unfiltered,
rules, sector-only and logistic all share the exact capital, XNYS sessions, source,
specification, risk-profile and cost context. Initial capital is USD5000, frozen
decision cost10bps/side or the separately identified stress context20bps/side.
Never mix contexts in one comparison. Expense debits are already included exactly
once in supplied net equity; report them separately without deducting again.
All noncash arms share the declared data-expense schedule; cash has zero data cost.

Report net return, maximum drawdown, total transaction/data expenses, average gross
exposure and paired incremental session returns against rules and the other arms.
For at least 20 sessions, report 95% one-sided lower bounds from paired 20-session
moving blocks (10000 draws, seed20261203). Shorter series have an explicit missing
bound, not a fake zero or PASS. This report is descriptive, never a strategy pass
or prospective confirmation. AUC alone cannot substitute for these account metrics.

Reject missing arms, mismatched contexts/calendars, nonfinite or negative equity,
missing/negative costs or exposure, incorrect initial capital and resurrection of
a zero-equity account. The context hashes identify supplied accounting evidence;
schema validation alone does not authenticate or certify its economic truth.

Before any real outcome, the Claude review clarified the implementation boundaries:
assembly binds account sessions to the entire declared evaluation interval,
fingerprints normalize clocks to UTC, selected IDs bind each model arm to the
common population, and benchmark arms have no selected model IDs. Gross exposure
is a fraction of current equity; its risk compliance remains the native replay's
responsibility. Standalone account diagnostics are explicitly unbound; only the
assembly provides the matched-selection-and-period report. Dependency failures
make that report unavailable rather than turning an environment defect into cash.

Final pre-outcome integrity checks also bind the whole selection audit and each
fold's actually used training evidence. Unknown failure reasons are not reportable;
prediction flags/probabilities must agree with the fixed threshold and abstention.
Common feature failures are counted once before every model arm. Runtime dependency
checks occur before sample minima and record numpy/pandas/scipy/sklearn versions.
These fingerprints detect inconsistent or altered records; they do not authenticate
the producer. Genuine source manifests and reviewed executable labels remain required.

Pre-outcome native-adapter integration (#264): the final interval may end at New
York midnight inside a calendar quarter. This preserves the already fixed
exclusive2026-11-28 sample end. Fit remains at the quarter start, with identical
features, training/embargo/minima and costs; later-quarter decisions are not passed
to the fit/prediction call. The partial final interval is shared by all account
arms, rather than shortening to September or extending to December. Complete
quarter evaluations continue unchanged.
