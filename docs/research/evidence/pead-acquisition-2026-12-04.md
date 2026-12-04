# Frozen PEAD acquisition attempt, December 4 New York

Issue #237, original window November 30 through December 6 unchanged.
At actual New York date 2026-12-04, the unchanged fetcher attempted the first
remaining symbol, MCK. It returned `vendor_message` and stopped, as required.
No response was accepted or replaced and no message body/credential was logged.

```json
{"new_accepted":0,"accepted_total":50,"failed":{"MCK":"vendor_message"},"stopped":"vendor_message","prior_hashes_unchanged":true,"acquisition_ended":false}
```

All 50 accepted response hashes match their manifest. The manifest is unchanged:
`db45b0cd48efbe1c8f8b45e90b4cd0df7f84600f6623eca9a031c17fdbd9fe8a`.
The acquisition record now includes one request and one run on December 4, in
addition to November 30/December 3's 25 requests each. No second attempt today,
alternate source, new window, purchase or quota bypass was used.

The same securely configured operation is
`python -m semiedge.research.earnings_history fetch --out C:/Users/ferri/projects/semi-edge/data/pead/earnings`.
It is deliberately not repeatable on this New York date. The session used the same
`fetch` function with AppSettings pointing to the existing ignored local settings;
no credential was printed or copied. Only the approved Alpha Vantage endpoint was
contacted by this attempt. The next permitted run is December 5 New York time,
within the original window. After acquisition legitimately ends, commit canonical
validation and honor its permission flag before the one-shot test. No return,
reaction, model or PEAD statistic was computed.
