# Paper trading readiness report

As of 2026-11-29. **SEMI-EDGE is not ready to paper trade, and no strategy is a candidate.**
Two independent conditions are both unmet.

## Condition 1: a strategy that passed its tests

None has. Of the eleven strategies in `docs/research/STRATEGY_REGISTRY.md`, nine were tested
against pre-registered gates and FAILED, and two are RETIRED (momentum_v1, which never had a
pre-registered test, and closing_momentum_v1, which was superseded before it ran). dip_v1 passed
its own holdout and then failed its replication on unseen symbols. The lead-lag program (H1) is in
Stage B. Its descriptive Stage A found strong same-minute co-movement and, for the well-covered
pairs, no positive correlation one minute later: 24 of 59 show a small negative next-minute
reversal and the rest include zero (`docs/research/LEAD_LAG_RESEARCH_RESULTS.md`).

Before paper orders, a candidate also needs a frozen forward SIM ledger with a fixed duration and
pass rule (the lead-lag plan specifies 120 sessions).

## Condition 2: an execution path that runs without a person

Not built yet (`docs/EXECUTION_READINESS_REPORT.md`): order management, position exits,
reconciliation, the scheduler and alerts are open.

## What is ready

- Paper-only broker access with a guarded client factory, and a SIM mode that can never submit.
- The risk manager and the state store.
- The SIM gateway (#164, merged).
- Historical data with validation, and the research tooling to test new hypotheses honestly.

## What would change this report

A strategy that passes every pre-registered gate, followed by a frozen SIM forward test that
passes its fixed rule, and an execution loop with reconciliation that has run in SIM. Until then,
no paper order should be placed.
