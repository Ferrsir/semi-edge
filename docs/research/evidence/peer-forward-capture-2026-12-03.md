# First prospective peer-earnings source snapshot

Issue #248, Finnhub capture contract committed at `fc989ae`; collector committed
at `7743a34` after ten synthetic transport/immutability/credential tests passed.

One approved Finnhub earnings-calendar request was made on New York date
2026-12-03. No Alpha Vantage, broker or order endpoint was contacted by this capture.
The existing ignored local credential was loaded by AppSettings in process memory;
no credential was printed or copied to another file.

- Capture start: `2026-12-04T01:07:36.721405+00:00`.
- Actual receipt: `2026-12-04T01:07:36.923520+00:00`.
- Requested date range: `2026-12-03` through `2027-01-17`, inclusive vendor parameters.
- Response rows: **486**; U16 rows: **3**.
- Original response SHA-256:
  `41ecf43bd3e6e1eb601e974b21b101960b6d9073ee6a84cb291b1d8a4605c521`.
- Local raw directory:
  `C:/Users/ferri/projects/semi-edge/data/peer-earnings/snapshots/finnhub/2026-12-03`.

These are source-availability observations only. An estimate observed after an
issuer already published cannot become pre-announcement consensus. Neither EPS
basis, exact issuer publication timestamps, completeness of peer-quarter coverage
nor a peer strategy signal is established by this calendar response. No return or
earnings-surprise statistic was computed, and no prospective confirmation began.

Raw bytes and attempt/result records remain local in ignored storage. Accepted
bytes are never replaced; the collector refuses another attempt for this New York
date. The equivalent CLI for a later date is:

```powershell
uv run --no-sync python -m semiedge.research.peer_forward_capture --out C:/Users/ferri/projects/semi-edge/data/peer-earnings/snapshots/finnhub
```

Run from the correct locked worktree with the existing Finnhub credential supplied
securely in its process environment or ignored local settings. This capture used
the same `capture` function with AppSettings pointing to the existing local file.
No scheduled process or unattended collection was installed. Next permitted date
for this collector is December 4 New York time.

PEAD remains at its original 50 accepted responses and unchanged acquisition state.
Its next permitted Alpha Vantage batch is separately December 4 New York time,
within the original November 30–December 6 window. The peer collector never reads
or mutates that acquisition state.
