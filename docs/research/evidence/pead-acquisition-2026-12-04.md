# Frozen PEAD acquisition attempt, December 4 New York

Issue #237, original window November 30 through December 6 unchanged.
At actual New York date 2026-12-04, the unchanged fetcher attempted the first
remaining symbol, MCK. It returned `vendor_message` and stopped, as required.
No response was accepted or replaced and no message body/credential was logged.

Source is pinned to the previously reviewed `7c29da4`; the evidence snapshot is
`3cba63cdda9ae470cbd03beab03181589e6d9bc1`. This reproducible comparison is empty:
`git diff 7c29da4 3cba63c -- src/semiedge/research/earnings_history.py`.
The JSON below is the session wrapper's summary, not verbatim CLI stdout. Both
days used the same fetcher; the December 4 wrapper additionally reported the
post-run `acquisition_ended` check. Its omission from December 3's summary is a
reporting difference, not a fetcher output-schema change.

```json
{"new_accepted":0,"accepted_total":50,"failed":{"MCK":"vendor_message"},"stopped":"vendor_message","prior_hashes_unchanged":true,"acquisition_ended":false}
```

All 50 accepted response hashes match their manifest. The manifest is unchanged:
`db45b0cd48efbe1c8f8b45e90b4cd0df7f84600f6623eca9a031c17fdbd9fe8a`.
The acquisition record now includes one request and one run on December 4, in
addition to November 30/December 3's 25 requests each. No second attempt today,
alternate source, new window, purchase or quota bypass was used.
Post-run `acquisition.json` SHA-256:
`11c82c52e250161cb3a563676f5a22ab2b74dec096cd24511af166a62f4683d5`.
Raw files are local and excluded from version control by `.gitignore`'s `/data/`
rule; `git check-ignore data/pead/earnings/x.json` confirms it.

The same securely configured operation is
`python -m semiedge.research.earnings_history fetch --out <DATA_ROOT>/pead/earnings`.
It is deliberately not repeatable on this New York date. The session used the same
`fetch` function with AppSettings pointing to the existing ignored local settings;
no credential was printed or copied. Only the approved Alpha Vantage endpoint was
contacted by this attempt. The next permitted run is December 5 New York time,
within the original window. After acquisition legitimately ends, commit canonical
validation and honor its permission flag before the one-shot test. No return,
reaction, model or PEAD statistic was computed.

`vendor_message` is the fetcher's sanitized classification, not a verified quota
diagnosis; this attempt consumed one recorded request. If coverage is inadequate
when the original window closes, canonical validation must deny permission and
the one-shot test must remain blocked. Do not extend the window or substitute data.
