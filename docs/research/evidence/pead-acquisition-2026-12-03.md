# PEAD acquisition continuation, 2026-12-03

Issue #237, child of #221. Operational acquisition evidence only: no stock-price return,
earnings-reaction statistic, model training or PEAD test was computed.

The existing acquisition began on **2026-11-30**. Its unchanged seven-calendar-day window
ends **2026-12-06**. Before today's run there were 25 accepted responses, and the acquisition
record contained only the November 30 run and its 25 requests.

Today's single permitted run used the unchanged reviewed
`semiedge.research.earnings_history.fetch` on main `7c29da4`, with the existing U60H order,
15-second pacing, first-valid-and-frozen acceptance and 25-request daily limit. The credential
was loaded by `AppSettings` into process memory; it was never printed, placed in a command
argument, committed or sent to another service. The only remote service contacted by this
task was the approved Alpha Vantage earnings-history endpoint.

Outcome summary constructed by the session's reporting wrapper around `fetch` (not
verbatim CLI stdout; the wrapper counts accepted responses and verifies prior hashes):

```json
{"new_accepted":25,"accepted_total":50,"failed":{},"stopped":"daily_limit","prior_hashes_unchanged":true}
```

All 25 prior response files retained their pre-run SHA-256 hashes. After completion, every
accepted response's bytes were checked against its manifest hash; manifest membership is a
subset of the frozen U60H universe. Raw responses remain local, outside version control:
the root-anchored `/data/` rule in `.gitignore` excludes the acquisition directory.

Snapshot identifiers after today's batch (they will change after a later permitted batch):

- `manifest.json`: `db45b0cd48efbe1c8f8b45e90b4cd0df7f84600f6623eca9a031c17fdbd9fe8a`
- `acquisition.json`: `1b91d18450c671d2153ad70fbcdf1b186517ff53c5d1c3c3b8163ca713be8e65`
- Still missing: MCK, AEP, EXC, XEL, SRE, ED, PSA, O, EOG, VLO.

## Reproduction and next step

This operation is deliberately not repeatable on the same America/New_York calendar day. The public CLI for the
same acquisition path is:

```powershell
python -m semiedge.research.earnings_history fetch --out <DATA_ROOT>/pead/earnings
```

Run from the correct locked worktree with `ALPHAVANTAGE_API_KEY` supplied securely in its
process environment or ignored `.env`. This session invoked the same `fetch` function with
`AppSettings(_env_file=<existing ignored local file>)`; it did not copy the credential file.
The fetcher records the run before sending requests and refuses a second run today.

**The PEAD test may not run yet.** Ten symbols are missing, the original acquisition window
is still active, and no completed canonical earnings-validation report has been committed.
The next permitted batch is **2026-12-04, America/New_York**; it may request the remaining ten if the unchanged
window/quota checks allow it. No automatic job was scheduled. After acquisition legitimately
ends, generate and commit the canonical validation report, verify its coverage/permission
flag, then run the already-reviewed one-shot test through its existing guards. Do not replace
accepted responses, start another window, or label this interim record as that validation.

Validation of the unchanged fetcher/engine/runner on synthetic inputs:

```powershell
.venv/Scripts/python.exe -m pytest -q tests/unit/test_earnings_history.py tests/unit/test_run_pead.py tests/unit/test_pead.py
```

**54 passed**, with four existing pandas dependency warnings. No actual observations are
test fixtures. No trading client, broker order, risk change or strategy activation.
