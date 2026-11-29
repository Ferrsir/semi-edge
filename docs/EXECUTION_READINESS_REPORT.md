# Execution readiness report

As of 2026-11-29. Answers one question: could SEMI-EDGE today take a signal through to a closed,
reconciled trade without a person? **No.** The pieces below exist; the loop that joins them does
not. PAPER only; live trading is prohibited.

The target path is signal, validate, risk check, submit, confirm fill, manage position, exit,
reconcile, log.

| Stage | Status | Where | Evidence |
|---|---|---|---|
| Signal | Backtest-only signal engines; no strategy has passed its tests | `src/semiedge/backtest/`, `docs/research/STRATEGY_REGISTRY.md` | registry |
| Validate inputs | Done for daily and intraday caches (schema, sessions, placeholders, splits) | `src/semiedge/data/` | unit and safety tests on `main` |
| Risk check | Done: independent risk manager (exposure incl. pending orders, halts, earnings block R16) | `src/semiedge/risk/` (T8, #69) | 90 risk tests |
| Submit (paper) | Paper-only client factory and submission guard on `main`; SIM mode that never submits (#166, merged) | `src/semiedge/safety/` | safety tests |
| Submit (SIM gateway) | Client IDs, gateway contract and SimGateway: **in review**, Codex PASS at `e5ae00b` after 25 findings fixed | PR #164 | needs owner code-owner approval |
| Confirm fill | SimGateway fills with backtest parity rules (PR #164); no paper gateway adapter yet | PR #164 | — |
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
- Same-day execution contracts (PR #163, F-188): the session-only client-ID store and the order
  schema cannot yet represent repeated same-session decisions and stop-only protection.

## Next engineering steps, in order

1. Owner approves #164; merge, then #167 on top.
2. Revise #163 for F-188.
3. OrderManager and the bar-close SIM loop (#21/#23), then reconciliation (#22) and the
   scheduler (#24).
4. Alerts (#26) and the TrueNAS deployment (#27).

A strategy is not required to build and test steps 1 to 4: the SIM loop can run any frozen rule,
and none will run against the paper broker until a strategy passes its tests and the owner
decides.
