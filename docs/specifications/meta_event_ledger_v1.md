# Causal research event ledger v1 (#243)

Prospective infrastructure contract, 2026-12-03. Written before implementation
or new outcomes. This does not approve the proposed selector in #234, alter any
strategy, train a model, or authorize SIM/paper execution.

## Immutable evidence

The research-only module has no network, broker, configuration or file access.
Frozen, extra-field-forbidden Pydantic models contain tuples, never mutable
collections. Every strategy version pins a nonempty strategy identifier, a
40-character lowercase source commit and 64-character lowercase SHA256 hashes
for its specification, universe, cost assumptions and dataset manifest. Hashes
are identity assertions, not proof that the corresponding files exist; callers
must verify those artifacts before generating real events.

An opportunity pins its strategy version, symbol, information-window start,
decision time, named features, disposition and optional outcome. All times must
be timezone-aware and are normalized to UTC. Information start is no later than
decision. Features contain finite numbers with availability times no later than
decision, or explicit missing values with no availability time. Duplicate names
are invalid. Eligible opportunities require at least one feature and no missing
feature; rejected, unscorable and unfillable opportunities require a nonblank
reason. Missing outcomes stay absent, never become losing/zero-return trades.

Outcomes pin execution start, end, availability time and finite net return after
the versioned cost assumptions. Execution is strictly after decision; end is no
earlier than execution and availability is no earlier than end. A positive net
return means profitable; zero is not profitable. No label is invented by this
module. Historical fills and costs still require independent validation.

Event identity is SHA256 of canonical JSON containing the complete strategy
version, symbol and UTC decision time. At most one opportunity per version,
symbol and decision time is allowed. Features, disposition and outcomes are
deliberately excluded: relabeling cannot create a new opportunity. A ledger
rejects all duplicate event identities, including identical records; conflicting
strategy definitions under one identifier also fail. Ledger order is canonical
by decision time and identity. JSON round trips preserve evidence and reject
unknown keys, nonfinite values and malformed types.

## Fold selection

Callers supply explicit aware train-start, fit-cutoff, test-start and exclusive
test-end timestamps with train-start < fit-cutoff <= test-start < test-end.
They supply strictly ordered, unique session-start timestamps from a separately
verified exchange calendar; the test-start must be exactly one supplied session
start. The module cannot verify calendar provenance or missing holidays itself.
An explicit nonnegative embargo count is required, with enough prior sessions.
The embargo boundary is the session start that many sessions before test-start;
zero means test-start itself. No weekday arithmetic or inferred calendar.

Training requires eligible, labeled events with decision in [train-start,
fit-cutoff), outcome availability <= fit-cutoff, and outcome end strictly before
the embargo boundary. An event is also purged if its closed information/outcome
interval overlaps the closed information/outcome interval of any test event.
For unlabeled test events its interval ends at decision time. All events whose
decision falls in [test-start, test-end) remain in the test collection, including
rejected, missing-label and unfillable records. The fold returns every excluded
pre-cutoff candidate with one explicit reason; reason precedence is disposition,
missing outcome, late outcome, embargo, then overlap. Events outside the train
decision window are not training candidates.

This implements purged rolling-origin selection only; no post-test training
or symmetric cross-validation. Feature windows must honestly cover all inputs
used by an adapter. The function does not guarantee statistical independence,
adequate sample size, exchange coverage, model validity or economic edge.

Pre-adapter review hardening, 2026-12-04: symbols use canonical uppercase ticker
syntax; a present feature cannot be available before the declared information
window starts. Fold selection revalidates serialized ledger/window evidence, so
Pydantic model_copy/model_construct shortcuts cannot bypass the boundary checks.
These are input/provenance checks, not changes to any strategy or outcome.

## Acceptance before any adapter/model

Synthetic tests must demonstrate future-feature rejection, delayed label
exclusion, interval purging, session-based embargo, retention of rejected test
events, outcome-independent identity, conflicting/duplicate rejection, immutable
round trips, finite inputs and explicit failures. Full repository pytest, Ruff,
format and mypy checks are required. No market data is needed for this slice.
