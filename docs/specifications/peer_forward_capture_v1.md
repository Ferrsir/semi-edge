# Peer earnings forward source capture

2026-12-03, #248, before the first capture or any peer outcome. This is source
evidence collection, not a strategy test or retrospective point-in-time archive.

Once per New York calendar day, request Finnhub's approved earnings-calendar
endpoint for today through today+45 calendar days, in one request. Use the existing
credential-safe, redirect-refusing transport and fixed token header. Never call
Alpha Vantage from this collector; the frozen PEAD acquisition/quota is separate.
No order endpoint, purchase, scheduler or background process is introduced.

Reserve an exclusive date directory before sending the request and record actual
capture start/receipt UTC clocks. A prior attempt, including a failure, prevents
another request for that date through this collector. No retry loop, replacement
or backdating flag. Preserve raw bytes for an accepted JSON earningsCalendar list,
their SHA-256, request date bounds and U16 row counts. Reject non-200/oversized/
malformed/duplicate-field responses with fixed error codes. Never print a token,
request headers, raw response or transport exception; refuse credential echoes.

Current vendor estimates and scheduled dates are observations available no earlier
than actual receipt. Missing or ambiguous release time, EPS basis, consensus or
quarter coverage stays missing. Source capture does not verify an issuer release,
create a historical estimate timestamp, close the peer test's data gate or start
prospective confirmation. Raw snapshots remain in ignored local storage; only
hash/count/capture evidence belongs in the public repository. Later adapters must
retain the originals and apply the frozen eligibility/verification contract.
