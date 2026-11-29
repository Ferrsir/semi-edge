# Project status

As of 2026-11-29. The live task board is `BOARD.md`; this page is the summary.

**Bottom line:** no trading edge has been found. The platform is partly built: data, risk and the
research tooling work; the automated paper-trading loop does not exist yet.

## Research

- Eleven strategies registered: nine FAILED their pre-registered tests, two are RETIRED
  (`docs/research/STRATEGY_REGISTRY.md`).
- Lead-lag program (`docs/research/LEAD_LAG_RESEARCH_PLAN.md`, PR #188): 1-minute data for
  2019-2022 fetched and validated; Stage A (descriptive) done; Stage B (1,632 tests with
  Romano-Wolf correction) passed its independent engine review (Codex PASS at `1c4784b`); its
  version 1 run finished and its version 2 run (the decision version) was stopped by low memory and
  is to be rerun. Neither run is in the results document yet; the decision run will be recorded
  there when it completes.
  Results: `docs/research/LEAD_LAG_RESEARCH_RESULTS.md`.

## Engineering

- Merged in this recovery: #152 (F-179), #158 (F-180), #160, #170, #178, #182 (failed strategies
  kept as research records), #164 (SIM gateway), #163 (same-day execution spec), #166 (SIM mode),
  #176, #157, the recovery audit (#184), the governance updates #192/#193, and board updates.
- In review: #188 (1-minute data and lead-lag engines), #167 (SIM DB), #190 (ADR-019).
- Execution loop: see `docs/EXECUTION_READINESS_REPORT.md`.

## Waiting on the owner

1. Decide N1:U16 (F-236): pre-register and test once, forward-test only, or drop.
2. Decide ADR-019 (PR #190).

Governance (owner decisions, 2026-11-29): GitHub no longer requires code-owner review or dismisses
approvals on push. Merges are gated by the required checks and a cross-provider exact-head review;
safety guards and risk ceilings still need the owner under AGENTS.md rule 2.

## Next

Finish the lead-lag program (Stage B, then C and V if anything passes), build the SIM execution
loop, then reconciliation, scheduler, alerts and the TrueNAS deployment.
