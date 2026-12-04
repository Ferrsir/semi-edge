# Earnings research continuation, #248

2026-12-03 New York calendar date (UTC already December 4). No new outcome read.

## Frozen own-stock study

`pead_v1` remains unchanged: U60H, positive surprise and positive SPY-adjusted
reaction, next-open entry through session a+20 close, one original test.
Its spec expressly excludes an account replay; cash/ETF comparisons for a later
common replay must not be added to its one-shot pass criteria.

Read-only integrity check found 50 accepted responses, all matching manifest
hashes. Manifest SHA-256 remains
`db45b0cd48efbe1c8f8b45e90b4cd0df7f84600f6623eca9a031c17fdbd9fe8a`.
The acquisition record still lists only November 30 and December 3, 25 requests
each. No vendor request was sent. The fetcher uses **America/New_York**, so UTC
December 4 does not authorize another batch while New York is still December 3.
The permitted original window ends December 6. Do not extend or restart it.

Next, on December 4 New York time or later within the original window, use the
unchanged acquisition path in #237/#240 to request remaining responses. When
acquisition legitimately ends, generate and commit the canonical earnings
validation report before running the reviewed runner. A passing input permission
flag and matching committed bar/earnings hashes are mandatory. Preserve either
PASS or FAIL; no retuning on U60H 2023-2026.

December 4 status update: the original first remaining MCK request returned a
vendor message and consumed that day's attempt. Accepted responses remain 50/60;
the next permitted attempt is December 5 New York. No same-day retry is allowed.

## New peer study

The experiment is frozen in
[`peer_earnings_v1.md`](../specifications/peer_earnings_v1.md).
The initial spec commit is `fac7a57670805f679915efb3284f39734a996371`.
The follow-up clarifies that calendar completeness covers the completed reaction
close and availability ends at the 15-minute decision cutoff; late forward receipts
are retained but unusable. No peer data/outcomes preceded either commit.

`semiedge.research.peer_earnings` implements only the price-free observation
contract and receipt journal. It does not calculate signals/returns or establish
the truth, historical availability or licensing of source assertions. A source
hash is evidence identity, not independent verification. No timestamped consensus
dataset or contemporaneous U16 earnings-calendar archive is currently validated.
That blocks the historical backtest. Do not use revised PEAD records as a shortcut.

From a locked checkout, an external reviewed acquisition adapter can validate and
record an observation JSON (the exact fields are the Pydantic models in the module):

```python
from pathlib import Path
from semiedge.research.peer_earnings import Observation, assess, record, read_record

observation = Observation.model_validate_json(Path("observation.json").read_bytes())
assessment = assess(observation)
# assessment.eligible concerns evidence only; no price signal was evaluated.
receipt = record(Path("data/peer-earnings/observations"), observation)
assert read_record(receipt) == observation
```

Keep source bytes and receipts in ignored local data storage, not public fixtures.
The journal uses exclusive file creation and refuses a second observation for the
same announcer fiscal period and peer. All rejected observations remain visible.
Receipts carry actual UTC capture time, import/forward origin, eligibility reasons,
decision usability, version and checksum. A late forward observation stays forward
with `decision_usable=false`; it cannot become an on-time trade decision. Historical
imports can support only a separately verified historical availability assertion.
Journal reading verifies canonical bytes, checksum, derived assessment, receipt
clock and filename. Partial writes fail validation and need explicit investigation;
they are never silently repaired or overwritten. Local files are not tamper-proof.

This is callable infrastructure, not a running collector, populated forward ledger,
or started prospective confirmation. Acquisition adapters, canonical peer input
validation and an executable account replay contract remain pending. The next coding
continuation added the signal/outcome engine and guarded offline runner described below.

## Implemented continuation: engine, runner and fixed filter

`peer_earnings_engine.py` now implements the frozen five-session event study,
including selection before price availability, reaction-only gates, separate
unknown/false signals, complete-path checks, fixed costs/stress, unexpected-release
flags, sector-relative outcomes and paired 20-session block-bootstrap gates.
It keeps excluded rows and cannot report overlapping event outcomes as account PnL.
The implementation contract was committed at `ebd809c`, with pre-outcome
clarifications at `c7ac969`; no actual peer study was run.

`run_peer_earnings.py` provides three local commands:

```powershell
uv run --no-sync python -m semiedge.research.run_peer_earnings record --observation observation.json --journal data/peer-earnings/observations
uv run --no-sync python -m semiedge.research.run_peer_earnings readiness --manifest docs/research/evidence/peer-inputs.json --inputs data/peer-earnings
uv run --no-sync python -m semiedge.research.run_peer_earnings test --manifest docs/research/evidence/peer-inputs.json --inputs data/peer-earnings --output data/peer-earnings/result-v1
```

These are command forms, not claims that the example input/manifest exists. Record
requires a truthful, fully supplied observation with source clocks/hashes. Readiness
hashes raw bytes and validates receipts without parsing daily bars. Test first
requires a committed manifest, clean committed engine/spec content, raw source and
receipt hashes, exact U16/SPY/SMH bar coverage and a committed independent PASS
record covering the exact engine/input digests. Engine text digests normalize CRLF
to LF consistently with repository attributes; input evidence hashes remain raw.
The PASS record points to the actual cross-provider review and explains archived
availability and rights. Its existence is provenance bookkeeping, not cryptographic
authentication of a reviewer; never create a fictitious approval to unlock a run.
No such real manifest/review record has been created here.

The test runner checks Alpaca/SIP/split provenance and aware fetch timestamps,
parses the exact hashed bytes through the fixed test end, and reserves an exclusive
output directory. `attempt.json` remains if a subsequent failure interrupts a run.
No success/failure report or earlier evidence is overwritten. A new directory is
not permission to retune or rerun the spent period.

`peer_filter.py` adds the prospectively frozen shared eight-feature vector and
fixed quarterly L2 logistic research fitter from `peer_filter_v1.md`. It uses
three-year training, the 20-session embargo, observable labels, training-only
scaling and the original sample minima. Insufficient evidence abstains. Known
planted and shuffled-label controls use synthetic inputs only. The event runner
does not silently call this fitter: real fitting still requires executable native
labels and the matched account replay. No real model artifact or operational
selector exists, and no neural challenger is implemented.

`peer_meta_evaluation.py` assembles the quarterly comparisons; the native input,
label and account adapters landed in #266 after scoped Claude review. Their
source-population digest includes declared candidates, original receipt usability
and dispositions, including unselected announcers. Pass that digest explicitly as
`source_population_sha256` to `walk_forward`. Common exclusions are ordered by UTC
decision clock and identity. The source manifest still requires genuine independent
availability/rights review; these internal consistency hashes cannot supply it.
Training audit counts/IDs, exclusion reasons, cutoffs, fixed minima, runtime and
fold predictions are checked again before accounting. Account metrics carry
`model_fit_status` and `fitted_folds`; NO_FITTED_FOLDS is an abstaining-model diagnostic.
Public report assembly requires original decisions, labels, the source
population digest and common exclusions. It rebuilds training evidence and
deterministic gates before accepting a persisted selection. Probabilities are
fitter assertions checked for consistency; reporting does not refit the model.
The existing L2 logistic implementation uses `l1_ratio=0.0` with the locked sklearn
API. No regularization setting has changed. The transitive runtime checks added
through F-1133 to F-1137 expand source/runtime validation, not strategy rules.

The subsequent `peer_forward_capture.py` implements one immutable approved-Finnhub
calendar snapshot per New York date, without any Alpha Vantage calls. Its first
actual capture is documented in
[`peer-forward-capture-2026-12-03.md`](evidence/peer-forward-capture-2026-12-03.md):
486 source rows, three U16 rows, raw bytes retained with actual receipt time.
This starts source evidence collection, not a running scheduler or a confirmed
earnings-signal ledger. Timing/basis/coverage verification remains mandatory.

## Staged comparison

Keep cash, SMH and the existing ETF replay as benchmarks. Compare the rules gate,
sector-only gate and pooled logistic on the same causal inputs, costs and periods.
No model is fitted in this delivery. Sparse earnings data may not meet #234's
training minima; report abstention rather than relaxing them. A neural challenger
waits for repeatable after-cost evidence and another prospective freeze.

Dip and breadth remain forward-only, divergence exploratory, subsector strength
deferred. Old failures stay recorded. No trading/risk permissions are changed.

## Validation commands

```powershell
uv sync --locked
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run bandit -q -r src/semiedge/research/peer_earnings.py
```

For optional research/dashboard coverage, install with
`uv sync --locked --extra dashboard --group research` and use `uv run --no-sync`.
Focused synthetic checks:
`uv run --no-sync pytest -q tests/unit/test_peer_earnings.py tests/unit/test_peer_earnings_engine.py tests/unit/test_run_peer_earnings.py tests/unit/test_peer_filter.py tests/unit/test_peer_meta_evaluation.py tests/unit/test_peer_forward_capture.py tests/unit/test_peer_snapshot_audit.py tests/unit/test_peer_native_replay.py`.
They exercise early closes, holidays, the exact release-close boundary, causal
availability, contamination of peer calendars, strict inputs, immutable identities,
late receipts and corrupted journals. No market observations are test fixtures.
Scan the full current source surface with `uv run --no-sync bandit -q -r src -ll`.
Synthetic fit-to-report and altered training/fold/runtime audit cases are covered;
this does not establish source authenticity, usable historical earnings or an
operational collector. Remaining journal/runtime prerequisites are tracked in #260.
