# Execution readiness report

As of 2026-11-29. Answers one question: could SEMI-EDGE today take a signal through to a closed,
reconciled trade without a person? **No.** The pieces below exist; the loop that joins them does
not. PAPER only; live trading is prohibited.

The target path is signal, validate, risk check, submit, confirm fill, manage position, exit,
reconcile, log.

| Stage | Status | Where | Evidence |
|---|---|---|---|
| Signal | Backtest-only signal engines; no strategy has passed its tests | `src/semiedge/backtest/`, `docs/research/STRATEGY_REGISTRY.md` | registry |
| Validate inputs | Schema, session and split checks on the daily and intraday caches; placeholder bars masked in the dip, intraday_dip, orb_inplay, closing_momentum, skill_follow and swing replays; not in `intraday_v1` (F-195) or the retired daily engine | `src/semiedge/data/` | unit and safety tests on `main` |
| Risk check | Done: independent risk manager (exposure incl. pending orders, halts, earnings block R16) | `src/semiedge/risk/` (T8, #69) | 90 risk tests |
| Submit (paper) | Paper-only client factory and submission guard on `main`; SIM mode that never submits (#166, merged) | `src/semiedge/safety/` | safety tests |
| Submit (SIM gateway) | Client IDs, gateway contract and SimGateway: **merged** (#164, `7ebdd36`) after Codex review rounds fixing F-183..F-187, F-246..F-281 and F-355 | `src/semiedge/broker/sim.py`, `src/semiedge/execution/client_ids.py` | Codex PASS |
| Confirm fill | SimGateway fills with backtest parity rules (#164); no paper gateway adapter yet | `src/semiedge/broker/sim.py` | — |
| Manage position / exit | Not built | issue #23 | — |
| Reconcile | Not built | issue #22 | — |
| Schedule | Not built | issue #24 | — |
| Log / dashboard | State store and read-only dashboard on `main`; SIM state DB and `--source sim` in PR #167 | `src/semiedge/state/`, `src/semiedge/dashboard/` | — |
| Alerts | Not built | issue #26 | — |
| Deploy (TrueNAS) | Not built | issue #27 | — |

## Open decisions and blockers

- Entry orders after a gap: ADR-019 proposal (PR #190, owner decision). Until decided, the daily
  engine can fill above the risk budget (F-189) and the replays resize in a way no broker order can
  (F-200).
- Same-day execution spec (#163, merged): F-188 and its follow-ups are resolved; the SIM
  OrderManager and BAR_CLOSE loop are fully specified for the `intraday_dip` replay family, with
  three P3 clarifications (F-386..F-388) to fold into the implementation.

## Next engineering steps, in order

1. Refresh and merge #167 (SIM state DB).
2. Implement the SIM OrderManager and bar-close loop per `docs/specifications/intraday_execution.md`
   §9 (#21/#23), then reconciliation (#22) and the scheduler (#24).
3. Alerts (#26) and the TrueNAS deployment (#27).

A strategy is not required to build and test steps 1 to 3: the SIM loop can run any frozen rule,
and none will run against the paper broker until a strategy passes its tests and the owner
decides.
