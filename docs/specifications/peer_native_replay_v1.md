# Peer native execution and label adapter v1

2026-12-04, #264, frozen before implementation or real peer outcomes. This fills
the execution contract explicitly left open by peer_earnings_v1; its event test,
groups, features, dates and five-session endpoint do not change. Research only.

## Causal opportunities and labels

Select the same announcer per peer/decision before features or prices, without
fallback, using the existing evidence engine. Then require all eight shared
features. Retain every exclusion. Information starts at the earliest of the
21-session feature lookback open and all release/consensus/calendar information
clocks, including quarter coverage start. Feature availability is reaction close
plus15 minutes. Each native opportunity binds the exact source observation.
The public execution/label boundary receives the complete declared candidate
population, including original receipt-usability flags, winners and exclusions.
It rebuilds and compares that full population; a winner-only list cannot stand in
for source evidence. Account assembly reconciles the same common exclusion audit.
These are consistency checks, not authentication of a caller's source claims.

Use the baseline's existing 3*ATR14 initial stop and 10*ATR14 target around the
peer's decision close; ATR is the already frozen simple-mean feature ATR. These
are inherited engineering choices, not parameters selected from an outcome.
No SMA trend exit is added to the earnings rule. Trail the stop upward only at
completed closes using close-3*causal ATR14, effective the following session.
The final mandatory time exit is a+5 close, with no discretionary extension.

Next-open full approved whole-share entry, adverse10bps/side (separate20bps
stress), zero fixed fees, unchanged RiskManager with exact risk_5k profile.
Use ADR-019 entry_cap with risk, allocation, cash and aggregate reservations.
Expire full size if slipped open exceeds cap; never resize using observed open.
No overlapping peer positions. Rank simultaneous distinct peers alphabetically.
Gate selection and actual risk/fill disposition are separate audit fields.

Reuse baseline stop-first tie handling, gaps at open, slipped sells, and entry
through a protective level sold at a later available open. Exit intents persist.
Missing held OHLC/marks blocks accounting with an explicit error, rather than
silently reusing stale marks or deleting a trade. Incomplete final holds remain
marked in accounts but cannot become completed labels. Future missing bars never
change a decision/gate. Daily-loss halts recompute each decision; drawdown latches
until human reset, with no simulated reset. Exits remain allowed during halts.

An isolated label replays the same native opportunity against an independent
USD5000 account with the same risk/costs and no data expense allocation. It is an
**executable counterfactual**, not a fill observed in a shared account. Only a
completed filled round-trip produces profitable=(net P&L>0); ties are false.
Risk rejection, no fill, missing/incomplete outcome stay explicit and unlabeled.
Conservatively outcome_end is exit-session close, availability close+15minutes,
even for an opening/intrabar exit. Never use SMH-relative event returns as labels.
No isolated counterfactual outcome is inserted into the ledger as a realized fill.

## Accounts and benchmarks

Initial USD5000; unchanged risk ceilings, one account-wide budget. Run unfiltered,
rules, sector-only and logistic against exactly the same complete-feature input
population and selected-announcer identities; log accepted IDs even when risk or
fills reject them. No future-based candidate culling. Debit the declared data
expense once at each session start for every noncash arm, before fills and risk;
cash has zero expense and zero interest. Slippage dollar costs are reported
separately but already included in equity, never debited twice.

ETF comparator reuses unchanged core_exposure_v1 signals, sizing and exit replay;
only the common per-session data debit and accounting adapter wrap it. Zero-debit
10bps output must equal the existing replay. Stress uses identical20bps for all
arms; no rule or reset changes. Source bundle additionally needs QQQ/IWM daily
bars, not a fabricated ETF series.

SMH reference shadows the unfiltered peer account's entry/exit exposure intervals,
using whole shares and the same costs/capital/expenses. It must also respect the
unchanged single-position25% and aggregate75% caps. Report unavailable rather than
raise a ceiling when exact matched allocation cannot fit. Opening exits use SMH
open; scheduled exits use SMH close. A peer intrabar stop/target gives no matching
SMH instant from daily bars: require a supplied, provenance-reviewed aligned price
with an exact compatible execution clock, or report unavailable. Daily native
bars alone cannot establish that clock, so no aligned quote can be accepted for an
unknown intrabar instant in this version. Do not substitute same-day SMH close.
Keep computed native arms, but assemble no seven-arm comparison when a required
benchmark is unavailable. Such a diagnostic is not a strategy result.

## Boundaries and evidence

Model fits remain at New York quarter starts, with the same trailing3y/20-session
embargo/minima. Support a final evaluation boundary at NY midnight inside a quarter
to honor the frozen exclusive2026-11-28 end, rather than shortening to September
or extending to December. Partial final quarter uses the same quarter-start fit;
all models/benchmarks share that exact final interval. Initial quarter starts
2023-01-01, whose first XNYS session is the frozen2023-01-03. No outcomes outside
the existing frozen decision sample enter any arm. Preserve incomplete holds.

Pure adapters accept already validated source bars and context; no market I/O or
real-data CLI is added. Genuine source/availability manifests, #260 journal/meta
prerequisites and independent exact-input/code review are still required before
real consumption or fitting. Synthetic tests prove causality, caps, halt persistence,
native exits, counterfactual label clocks, expenses, common gates, exact calendar
and benchmark refusals. No neural challenger or trading activation.
