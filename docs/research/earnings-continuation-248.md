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
validation, reviewed signal/outcome engine, and a separately frozen executable
account replay contract remain to be delivered after source feasibility is resolved.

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

Focused synthetic checks: `uv run pytest -q tests/unit/test_peer_earnings.py`.
They exercise early closes, holidays, the exact release-close boundary, causal
availability, contamination of peer calendars, strict inputs, immutable identities,
late receipts and corrupted journals. No market observations are test fixtures.
