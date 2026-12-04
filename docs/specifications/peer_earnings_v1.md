# Peer earnings read-through v1

2026-12-03, #248. Preregistration before this study reads any peer return.
Research only; no orders or strategy activation. Numerical choices below are fixed
design choices, not conclusions from the cited literature. The existing U16 price
history has already been inspected by other studies: historical results here will
be exploratory, even when predictions are out of sample for a fitted model.

## Scope and fixed relationships

Test whether positive earnings news predicts a later positive return in a related
company that has not yet reported in the same announcement season. All ordered,
distinct pairs within these groups are eligible; no cross-group pairs:

| Group | Members |
|---|---|
| Computing | NVDA, AMD, INTC |
| Networking/custom silicon | AVGO, MRVL, ANET |
| Equipment | AMAT, LRCX, KLAC, ASML |
| Design automation | CDNS, SNPS |
| Infrastructure hardware | VRT, SMCI |
| Memory (no eligible pair) | MU |
| Foundry (no eligible pair) | TSM |

This fixes all 16 names and 28 directed pairs, without return correlations.
ASML is grouped by equipment activity, separately from foundry TSM. No subsequent
regrouping, best-pair selection, directional leader selection or horizon sweep.
Single-name MU and TSM do not acquire artificial peers to increase the sample.

## Timestamped evidence gate

Before any prices or outcomes, commit a canonical input validation with raw-byte
SHA-256s, source identifiers, retrieval/availability timestamps, coverage counts,
conflicts and exclusions. Use only project-approved sources and licensed access;
new purchases require the existing total USD20/month budget and owner authorization.
Neither an issuer release nor a consensus vendor alone supplies every required fact.

Each announcer event needs an unambiguous timezone-aware publication timestamp,
issuer release evidence, fiscal-period identifier, finite reported EPS, and a
consensus estimate on the same accounting basis whose snapshot was available
strictly before publication. Record the source hash for the release and consensus
separately. Historical retrieval today is not evidence of historical availability.
For historical inputs the timestamp assertion must be supported by archived source
evidence. For forward inputs retain actual local receipt time as well.

Peer eligibility needs an archived as-of calendar: known next earnings publication
after the planned exit, no peer earnings publication since the start of the New York
calendar quarter containing the announcer release, and complete announcement coverage
from that quarter start through the completed reaction close. Calendar snapshots and coverage evidence
must be available by decision. Missing times, inconsistent EPS basis, conflicting
release dates, unknown next calendar event, incomplete coverage, duplicates and
unsupported availability claims reject with explicit reasons. Never infer a release
clock from a daily bar or use the eventual peer announcement to select entries.

Alpha Vantage's current/revised PEAD records alone do not satisfy this gate.
No qualifying timestamped U16 dataset has been demonstrated in #248. Until one is
validated and the engine independently reviewed, historical evaluation is BLOCKED
INPUT, not a failed signal test. Do not silently substitute unofficial feeds.

## Decision, signal and outcome

Reaction session a is the first XNYS session with close strictly after publication;
publication at the close maps to the following session. Decision is a's completed
close plus 15 minutes; all required evidence must have been available by then.
The 15 minutes is fixed processing latency, not an intraday trading signal.

Candidate population: every verified announcement and eligible same-group peer.
Rule gate: reported EPS minus pre-announcement consensus > 0 AND announcer
close-to-close log return at a minus SPY's matching return > 0. Both strictly positive.
Do not use a future fill or peer future return to form the gate.

Entry is a+1 open; exit is a+5 close (five sessions). Known peer earnings must be
strictly after that exit. If an unexpected peer release occurs during the hold,
retain the original trade and flag contamination; report its count and sensitivity
separately. Never retrospectively remove a losing contaminated trade. Fixed test
window: decisions 2023-01-03 through 2026-11-27; incomplete exits are counted, unscored.
No alternate horizons or signs. Negative surprises remain candidates for the
unfiltered control, not a new short-selling strategy.

Use split-adjusted Alpaca SIP price returns without dividends consistently. Apply
the existing daily-bar invalid/placeholder/duplicate dispositions. Missing stock,
SPY or SMH bars anywhere from reaction's prior session through exit make an event
unscorable, counted by reason. Same-peer/same-decision candidates are all retained
for research. Before applying any gate, the event comparison and replay both select
at most one per peer/decision, with announcer symbol ascending as the fixed tie
break. This same selected announcer is used by every arm. No overlapping peer positions; no discretionary replacement.

Decision cost is 10 bps per side, stress 20 bps, with the same fixed fees as the
existing replay. Primary event endpoint is peer entry-to-exit log price return
minus SMH's matching log price return minus two sides of cost. Also report own
net price return and SPY-adjusted return. This endpoint is descriptive and does
not imply an executable hedged trade. Deduct vendor expenses once at account level.

## Comparisons and evidence standard

Compare identical eligible events, entry/exit clocks, costs and periods for:
unfiltered peer entries; the rule gate; sector-only gate (SMH reaction return minus
SPY > 0, without announcer surprise/reaction); and the proposed pooled logistic.
Report paired rule-minus-sector-only differences as well as SMH-adjusted outcomes.
For each unique eligible peer/decision j, define the paired endpoint
`d_j = (I_rule,j - I_sector,j) * r_j`, with zero for rejected entries and `r_j`
the same cost-adjusted SMH-relative outcome. Its mean over all scorable candidates
is the incremental gate below; do not compare unrelated selected sample means.
Compare portfolio results with zero-interest cash, matched-capital SMH over the
same exposure intervals, and the unchanged core_exposure_v1 ETF replay from #239.
The latter is a benchmark series, not an alpha hurdle rewritten after results.

All portfolio arms share initial USD5000, unchanged 5k risk ceilings and latched
halts, whole shares, executable ADR-019 caps and one account-wide risk budget.
Do not run a portfolio until a separately committed adapter contract defines native
stop/cap/position sizing: this event study does not invent a stop from future prices.
The event endpoint cannot be reported as account return or account drawdown.

Report coverage/exclusions, all trials, net account return/drawdown, turnover,
exposure, expense and trade counts when replay is ready. AUC is diagnostic only.
Event evidence requires at least 150 completed rule-gated unique peer/decision
events, positive mean SMH-adjusted net return and a one-sided 95% lower bound above
zero, positive rule-minus-sector-only mean with the same lower-bound requirement,
positive stress-cost endpoint, positive mean in at least three calendar years and
at most 5% unscorable non-incomplete rule candidates. Both lower bounds use paired
20-session moving-block resampling of decision sessions, 10,000 draws, seed
20261203, linear percentiles; keep concurrent events together and include empty
sessions. Zero-event draws have mean zero. No model-selection claim from group tables.
Missing sample minimum means INCONCLUSIVE, failed coverage means FAILED INPUT;
otherwise unmet signal gates mean FAIL. Preserve every result without retuning.

## Model staging and forward record

This owner direction narrows the proposed #234 collection: dip/trend are not to be
rerun for rescue. #234/#243/#246 remain unmerged infrastructure proposals.
Do not modify PEAD's U60H rule, gates or test by pooling it into this experiment.
Its revised fundamentals cannot be relabeled as causal model features.

Before fitting anything, commit/review a common feature and executable replay
contract. All compared models get identical feature availability, candidate rows,
costs and periods. Use #234's pooled L2 logistic C=1, accept probability >=0.55,
training-only standardization, three-year training/quarterly evaluation, purged
overlapping labels and 20-session embargo, including its fixed sample minimums.
Sparse earnings samples may force abstention; do not relax minima after counting.
No trained model is delivered here. A small neural challenger requires repeatable
after-cost evidence from simpler versions and a new prospective freeze first.

The implementation in #248 first supplies a price-free causal observation adapter
and exclusive-create journal. It records actual capture time; retrospective imports
are labeled historical, never presented as events logged live. Late forward receipts
are retained with decision_usable=false; they cannot become historical decision evidence. Journal completeness
requires an explicitly operated ingestion process; no background process is implied.
A prospective confirmation needs a reviewed start/end-date and pass-rule freeze
before its first event. New events may be collected as evidence without claiming
that a confirmation experiment has started.

## Research basis and boundaries

[Frankel, Godigbe and Rabier, Information Spillovers at Earnings Announcements](https://doi.org/10.1111/1475-679X.12562)
find evidence that questions a simple common-information interpretation of earnings
co-movement. That supports testing a specific incremental endpoint rather than
assuming peers drift. This study's groups, five-session horizon and gates are our
untested choices; the paper does not validate them.

Priority remains PEAD then peer earnings. Dip uses fresh executable quote evidence
only; breadth compares identical entries with/without its frozen gate forward;
subsector strength is deferred; divergence remains exploratory until separately
frozen. No additional strategy is launched by this document.

## Pre-outcome clarification, 2026-12-03

Before any peer data or outcomes: calendar completeness ends at the completed
reaction close, with receipt by the decision cutoff. Late forward receipts remain
recorded but unusable for that decision. Deduplicate peer/decision candidates by
announcer symbol before all gates, and compare paired zero-for-rejection endpoints
on this common population. These clarify clock and comparison denominators; no
price, horizon or model parameter was selected from a result.
