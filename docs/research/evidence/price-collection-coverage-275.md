# Price-only collection: training coverage

2026-12-05 UTC, issue #275, PR #277. Exploratory reused history only.

The frozen collection does not support fitting: **0 of 32 quarterly folds** meets
the predeclared count gates. The largest included-member pool is **216 usable
training labels**, below the unchanged **1,000** floor; every fold abstains.
No model was fitted, no account-return comparison was run, and no strategy,
paper/SIM or integration-readiness PASS is claimed. Raw triggers are not training
samples. This result supplies no evidence of profitability.

The sample remains 2016-01-04 through 2026-11-13. It uses the existing 84-file
Alpaca SIP split cache, with the explicit whole-file ETF source mapping committed
before any counts. No new data was acquired, source was selected by performance,
threshold reduced, window extended or strategy changed. Held/pending suppression,
native execution caps, complete common features, label availability and the
20-prior-session embargo explain why raw counts cannot establish feasibility.

## Native coverage

| Member | Raw triggers | Admitted | Feature rejected | Native overlap | Completed native outcomes | Unfillable | Censored |
|---|---:|---:|---:|---:|---:|---:|---:|
| core_exposure_v1 | 5960 | 373 | 0 | 5587 | 294 | 77 | 2 |
| dip_v1:S1 | 1025 | 682 | 56 | 287 | 424 | 314 | 0 |
| trend_v1:T1 | 1268 | 482 | 0 | 786 | 254 | 228 | 0 |

Total raw triggers: **8,253**. Native outcomes include mechanical shadows whose
common features failed; completed counts are consequently upper bounds, not the
number of admissible training labels. There were no unknown-shadow dispositions
in this input run. Zero in a fold's pool means every member failed its individual
100-label minimum; it does not mean that no raw candidates existed.

## Historical training counts

Three-year trailing windows; available labels only, strictly before embargo cutoff.
Each included member needs at least 100 usable labels; included pool needs at
least 1,000, with at least 100 positive and100 negative labels. The final evaluation
period ends exclusively at 2026-11-14 New York midnight. All 32 folds fail the
pooled minimum. No fitted predictions or evaluation performance are reported.

| Evaluation quarter | Core labels | Dip labels | Trend labels | Included pool |
|---|---:|---:|---:|---:|
| 2019-01-01 | 66 | 64 | 58 | 0 |
| 2019-04-01 | 69 | 65 | 58 | 0 |
| 2019-07-01 | 81 | 89 | 66 | 0 |
| 2019-10-01 | 91 | 105 | 72 | 105 |
| 2020-01-01 | 86 | 105 | 79 | 105 |
| 2020-04-01 | 93 | 98 | 82 | 0 |
| 2020-07-01 | 92 | 86 | 81 | 0 |
| 2020-10-01 | 91 | 88 | 77 | 0 |
| 2021-01-01 | 96 | 95 | 81 | 0 |
| 2021-04-01 | 86 | 105 | 77 | 105 |
| 2021-07-01 | 88 | 101 | 80 | 101 |
| 2021-10-01 | 93 | 104 | 85 | 104 |
| 2022-01-01 | 98 | 113 | 94 | 113 |
| 2022-04-01 | 106 | 110 | 94 | 216 |
| 2022-07-01 | 99 | 96 | 87 | 0 |
| 2022-10-01 | 91 | 88 | 81 | 0 |
| 2023-01-01 | 89 | 84 | 72 | 0 |
| 2023-04-01 | 84 | 102 | 68 | 102 |
| 2023-07-01 | 84 | 109 | 64 | 109 |
| 2023-10-01 | 80 | 127 | 64 | 127 |
| 2024-01-01 | 83 | 112 | 65 | 112 |
| 2024-04-01 | 77 | 135 | 63 | 135 |
| 2024-07-01 | 77 | 138 | 59 | 138 |
| 2024-10-01 | 75 | 136 | 55 | 136 |
| 2025-01-01 | 67 | 136 | 56 | 136 |
| 2025-04-01 | 64 | 132 | 61 | 132 |
| 2025-07-01 | 66 | 139 | 64 | 139 |
| 2025-10-01 | 69 | 149 | 69 | 149 |
| 2026-01-01 | 72 | 151 | 77 | 151 |
| 2026-04-01 | 65 | 145 | 75 | 145 |
| 2026-07-01 | 68 | 129 | 72 | 129 |
| 2026-10-01 | 68 | 127 | 69 | 127 |

## Reproduction and integrity

Coverage ran from committed bookkeeping head `3ebb60d`, with source/config/spec/lock
identical to independently reviewed engine commit
`c016babe53c3b9fdf615805ffe54a23f516dc2b6`. The actual local Claude Pro CLI
[source/code and exact inventory PASS](https://github.com/Ferrsir/semi-edge/pull/277#issuecomment-7428212981)
approved this coverage-only operation. The committed review record was derived
from that genuine artifact after review, never from an unscoped code verdict.
Hashes prove consistency, not vendor truth, rights or cryptographic reviewer identity.

- Canonical input manifest: `4eb745a74e8b7694f4ff0fefe98d44827714c57c1abfedd90cccc9febe6fb5d4`.
- Engine/runtime: `06dadb3bb72d5551cbec017453da9114d99cc4e4ad9b0623fe15694d2b5267f5`.
- Genuine local review artifact: `3d604c825aa2dfee9bc6896c8f4e37bcca91f016ca02ee33012ad56f18bb5982`.
- Local `attempt.json` bytes: `f7c790122f23fb7488af3192fd1b6ef3c6a8f326e55ac1fe0c8a696b7267f407`.
- Local `candidates.json` bytes: `6192505f90981908a28d9ed992b4cef0372d52481220cf2c0386c05b27c662fc`.
- Local `coverage.json` bytes: `dbde655c2752aa16dde6140d2f67fe8ec524e72307683b9cf5e146c2048a8757`.

Exact executed command, in the #275 worktree:

```powershell
.venv/Scripts/python.exe -m semiedge.research.run_price_collection coverage --data-dir C:/Users/ferri/projects/semi-edge/data --etf-data-dir C:/Users/ferri/projects/semi-edge/data/core-exposure/2026-12-03 --manifest docs/research/evidence/price-collection-inputs-275.json --review docs/research/evidence/price-collection-review-275.json --review-artifact C:/Users/ferri/projects/semi-edge/.review-validation/claude-price_collection-c016babe53c3.jsonl --output C:/Users/ferri/projects/semi-edge/data/price-collection/coverage-275-v1
```

Output directories are exclusive; reproduce with a new destination and unchanged
source bytes, frozen manifest and genuine review artifact. The original cache and
coverage attempt are preserved. Candidate outcomes and raw prices remain local and
ignored. The public report contains only counts, limitations and integrity evidence.

## Consequence and remaining work

Stop before fitting under this protocol. The generic collection fitter, planted
and shuffled controls, common-account replay and full reviewed native-label
provenance are unimplemented gates. F1151..F1154 in AUDIT_REPORT remain prerequisites
before any fitted use: additional runtime dependency pins, independent cost-component
rederivation, equity-root/post-END routing regressions, and per-symbol missing-session/warm-up diagnostics. Completing infrastructure
alone cannot cure the observed sample shortfall. Do not lower minima, expand members
or alter strategies in response to this result; any future research design requires
a new pre-outcome specification and a separately justified dataset.

Historical earnings archive gaps and the pre-existing PEAD retry window are unchanged.
No vendor query, order, credentials, risk change or background automation was involved.
