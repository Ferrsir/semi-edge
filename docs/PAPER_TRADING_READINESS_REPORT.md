# Paper trading readiness report

As of 2026-11-29. **SEMI-EDGE is not ready to paper trade, and no strategy is a candidate.**
Two independent conditions are both unmet.

## Condition 1: a strategy that passed its tests

None has. Eleven strategies were specified and tested before their results were read; all failed
(`docs/research/STRATEGY_REGISTRY.md`). dip_v1 passed its own holdout and then failed its
replication on unseen symbols. The lead-lag program (H1) is in Stage B; its descriptive Stage A
showed no cross-stock correlation beyond the same minute for the well-measured pairs
(`docs/research/LEAD_LAG_RESEARCH_RESULTS.md`).

Before paper orders, a candidate also needs a frozen forward SIM ledger with a fixed duration and
pass rule (the lead-lag plan specifies 120 sessions).

## Condition 2: an execution path that runs without a person

Not built yet (`docs/EXECUTION_READINESS_REPORT.md`): order management, position exits,
reconciliation, the scheduler and alerts are open.

## What is ready

- Paper-only broker access with a guarded client factory, and a SIM mode that can never submit.
- The risk manager and the state store.
- The SIM gateway (PR #164), pending the owner's approval.
- Historical data with validation, and the research tooling to test new hypotheses honestly.

## What would change this report

A strategy that passes every pre-registered gate, followed by a frozen SIM forward test that
passes its fixed rule, and an execution loop with reconciliation that has run in SIM. Until then,
no paper order should be placed.
