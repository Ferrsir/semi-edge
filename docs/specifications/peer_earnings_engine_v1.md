# Peer earnings engine implementation contract

2026-12-03, #248, before reading any actual peer outcomes. Implements
`peer_earnings_v1.md`; does not change its groups, signal, horizon, costs or gates.

- The pure engine accepts observations plus receipt usability, cleaned daily bars
  aligned to the full XNYS calendar, and optional realized peer-publication timestamps
  used only to flag contamination after entry. No realized timestamp can select or
  reject an entry. It retains all rejected and collision rows with explicit status.
- Duplicate event identities are invalid input. Eligible same-peer/decision rows
  select the alphabetically first announcer **before** reading price availability
  or applying any gate. Missing bars never cause a fallback to another announcer.
- Missing reaction bars leave gates unknown. Count these as unscorable data
  failures; for coverage use the conservative union of known rule signals and
  unknown-reaction candidates, excluding incomplete holds. Missing later bars
  preserve already-decided signals. The announcer, peer, SPY and SMH each require
  complete daily rows from a-1 through a+5 as specified. No filling missing bars.
- Unknown reaction gates are distinct from false gates. Neither may enter a model
  as if it were an observed negative label. Out-of-window, duplicate-peer-decision,
  invalid-evidence and late-forward rows cannot enter the comparison denominator.
- All raw rows are retained. For scorable selected rows, report rule, sector-only
  and unfiltered own/net, SPY-relative and SMH-relative price returns, plus stress
  outcomes. Cash is zero at event level. These are event diagnostics, not account
  return, drawdown, or an executable hedged portfolio. No ETF account replay is
  synthesized by adding overlapping event returns.
- The paired incremental endpoint is zero for a rejected arm, and uses the same
  outcome when both arms enter; identical gates therefore have exactly zero
  incremental effect including costs. Sample counts include all selected scorable
  candidates. Bootstrap draws resample common 20-session blocks with empty sessions,
  summing event numerators/counts, seed 20261203, 10,000 draws, fifth percentiles.
- Gate precedence: failed coverage -> FAILED INPUT; fewer than 150 completed rule
  events -> INCONCLUSIVE; otherwise all signal gates must pass or verdict FAIL.
  Coverage with an empty population fails closed. No bootstrap is attempted on a
  truncated calendar or malformed table. Gate output contains no JSON NaN/infinity.
- A historical runner requires a committed input manifest, clean/committed engine,
  and a committed independent PASS review artifact for exact engine content **before** opening
  bar files. The manifest pins spec/engine versions, evidence receipt hashes,
  approved-source raw evidence hashes and daily-bar hashes, plus verification of
  historical availability/rights. The review pins the digest of the engine files/specs, excluding the review artifact
  itself to avoid a self-referential commit hash. A Boolean CLI flag cannot waive this.
- Validation/readiness may hash raw bytes and validate receipt/source contracts,
  but must not parse daily bars or compute any return. Readiness reports all
  blockers. Test output is exclusive-create, so reruns cannot overwrite results.
- Real historical data remain blocked until this contract and engine are reviewed
  and a complete, truthful canonical manifest exists. No manifest or review is
  fabricated to unlock a run. Synthetic tests exercise the engine and runner gates.

The existing PEAD runner and its one-shot acquisition/validation rules stay unchanged.
The common account replay and fitted logistic filter remain subsequent work with
their own committed causal-feature/execution contract.
# Pre-outcome review clarifications

Unexpected peer publications in `(decision_at, exit_close]` are flagged, including
the overnight interval before entry. Retain the primary sample and gates; also
report descriptive rule and paired means after removing contaminated events.
Historical-import receipts are usable only for decisions from January 3, 2023
00:00 America/New_York through before November 28, 2026
00:00 America/New_York, the existing historical sample's end boundary. Receipts
pin that cutoff. Forward-era events cannot be relabelled into the historical set.
No collection or sample window is extended by this integrity check.

Before readiness, the runner checks actual imported engine/evidence/h6/calendar/
quality module locations against reviewed repository paths and verifies installed
numpy/pandas/pyarrow/exchange-calendars/pydantic versions against `uv.lock`.
Dependency or module-path disagreement blocks even a sparse sample. Event costs
remain the frozen basis-point endpoint; fixed fees belong to matched account
replays. The bootstrap uses non-circular contiguous session blocks.

Nonpositive surprises make the AND rule false even with missing reaction bars;
only positive surprises with unknown reactions enter unknown-rule coverage. Import
chain package initializers are also pinned and path-checked. Transitive calendar
and validation dependencies are locked, including tzdata on platforms that require
it; the exact Python runtime is recorded. Multi-version ambiguity fails closed.
