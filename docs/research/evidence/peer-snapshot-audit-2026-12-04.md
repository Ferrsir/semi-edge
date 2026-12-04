# Approved peer snapshot audit, 2026-12-04

Issue262 remains BLOCKED INPUT. This is a price-free inspection of the already
saved Finnhub snapshot, with no vendor request, purchase, bar read or model fit.
Audit source committed first at a30f6f8; contract at f9a62c1.

From the isolated archive worktree, the executed audit operation resolves to:

```powershell
.venv/Scripts/python.exe -m semiedge.research.peer_snapshot_audit --snapshot ../../semi-edge/data/peer-earnings/snapshots/finnhub/2026-12-03 --output ../../semi-edge/data/peer-earnings/reports/2026-12-04-snapshot-audit-262.json
```

Inputs and report are local under the ignored root data directory. The CLI refuses
an existing output; an independent rerun must use a fresh output filename.

Result: local byte/metadata integrity verified; 486 raw rows, 3 U16 schedule rows,
3 observed finite estimates, zero malformed rows. U16 names MU/AVGO/SNPS are source
observations, not verified announcements or signals. Their local receipt clock is
2026-12-04T01:07:36.923520+00:00, not a reconstructed publication clock.

| Artifact | SHA256 |
|---|---|
| attempt.json | `8c00feb6afa17440910908bb2c0872e960974de8238b7004b16329f53356b044` |
| result.json | `66797611b923edb4bc6e2d0cc70bb3e6b3a83d4cadd0948490789c39014e6662` |
| response.json | `41ecf43bd3e6e1eb601e974b21b101960b6d9073ee6a84cb291b1d8a4605c521` |
| audit report | `abda024e6a8fd3d1a995c5d18cc7ef2c5e82b5073a5f513f7d093bd850e88327` |

Both historical_ready and verified_event_ready are false. Missing evidence:
issuer release/exact publication, matching EPS basis/currency/unit, verified
pre-publication consensus archive, complete as-of peer calendars, and independent
availability/rights review. The capture also occurs after the frozen historical
sample. Extra fields or a current estimate cannot promote this calendar into a
historical event bundle. No canonical Manifest or Review JSON was created.

## Official schema check

The [official Finnhub SDK](https://github.com/Finnhub-Stock-API/finnhub-go/blob/master/model_earning_release.go)
defines date, broad session category, year/quarter and actual/estimated EPS. Its
hour category does not give an exact publication instant or an archived consensus
vintage. This is a documentation inspection, not use of a third-party data feed.

[Alpha Vantage documentation](https://www.alphavantage.co/documentation/#earnings)
describes quarterly EPS, estimates and surprise data; its estimates endpoint also
describes revision history. Those descriptions alone do not prove that a retrieved
value was the available pre-announcement consensus for our required clock and basis.
No additional AV endpoint was queried and the frozen PEAD acquisition was untouched.

With four quarterly reports per company/year, the fixed28 directed pairs imply
28*4*3=336 potential pair rows in three years before eligibility/dedup. This is a
conditional design calculation, not a measured sample count or result. It explains
why the frozen1000-row fitter minimum can force abstention; do not lower it or
pool failed old strategies to create an apparent fitted result.

Next: retain timely approved snapshots, add independently verified issuer/basis/
period/coverage evidence, and obtain a real source-rights/availability review.
Historical readiness stays blocked until a genuine archive establishes those facts.
