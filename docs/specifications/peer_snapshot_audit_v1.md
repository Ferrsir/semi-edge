# Approved peer snapshot readiness audit

2026-12-04, #262. Price-free inspection of an existing immutable Finnhub calendar
capture, not a historical archive adapter or a research permission artifact.

Read only attempt.json, result.json and response.json from the explicitly named
snapshot directory. Bound reads, reject duplicate/nonfinite JSON, require matching
source/date/symbol/clock metadata, completed capture, correct raw SHA256 and exact
row counts. Actual receipt time is an asserted local capture clock; the audit
checks its consistency, not cryptographic authenticity. Do not infer publication
time from bmo/amc/dmh or from a date, and do not reinterpret retrieval as historical
availability. Do not read bars, credentials or contact any endpoint.

Report sanitized schema/count evidence, each U16 schedule observation's receipt
clock and missing requirements, invalid/conflicting/duplicate rows and all input
hashes. A present estimate is only an observed vendor value, not a verified EPS
consensus with accounting basis, currency/unit and fiscal-period match. Date/hour
are schedule observations, not proven realized release timestamps. Future peer
calendars do not establish complete quarter-to-decision historical coverage.

This adapter always reports historical_ready=false and verified_event_ready=false:
its supported calendar schema does not supply issuer release/clock proof, verified
EPS-basis/unit matching, pre-release consensus archive and complete as-of peer
calendar evidence together. Even extra unrecognized fields cannot promote a row.
It emits no Observation, model label, canonical engine Manifest or Review JSON.
Genuine source-specific archived evidence and independent availability/rights
review remain separate work. A failed capture/corruption returns explicit fixed
blockers; absent facts are never zero/false labels or fabricated defaults.

The CLI writes a new exclusive output file only. Synthetic malformed/clock/hash/
duplicate/count/schema/empty/missing-field tests are required. An operational
gap report may inspect the already approved local archive without a new request;
it must retain the blocked state and quote its reproducible command.
