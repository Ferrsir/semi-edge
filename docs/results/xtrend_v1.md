# Results: `xtrend_v1` (cross-asset trend)

**Verdict: FAILED** (G2, G3 and G4 fail). The rule made money and beat cash, but a plain 60/40
portfolio of SPY and IEF did better on return and on risk-adjusted return, with a similar
maximum drawdown. Drawdowns throughout are measured on month-end equity, as the spec fixes; they
do not show losses inside a month. Nothing is changed to rescue it (spec, "If it fails").

- Spec: `docs/specifications/xtrend_v1.md`, frozen at `421faf4` (#197) before any bar of nine
  of its eleven symbols was fetched; reviewed by Codex before data (PASS at `755ed57`).
- Data: `docs/research/evidence/xtrend-validation.md` (hashes, provenance, validation).
- Runner reviewed by Codex before the run (PASS at `97d839a`). One run, no variant.
- Command, from the main checkout, at `97d839a`:
  `python -m semiedge.research.run_xtrend --data-dir data --output data/reports/xtrend/run-97d839a`.
  Report SHA-256 `7deb55a955847ce2350460f5bef3c9b652346527383cb056197318abc45f8d4c`.
- Period: first trade at the open of 2017-02-01, last close 2026-11-27; 118 monthly returns.

## Gates (decision cost 5 bps per side)

| Gate | Rule | Result |
|---|---|---|
| G1 | compound annual return above SHY's | **pass**: 8.37% vs 1.80% |
| G2 | Sharpe (excess of SHY) at least B1's | **fail**: 0.585 vs 0.769 |
| G3 | max drawdown no worse than 60% of SPY's | **fail**: -18.9% vs limit -14.4% (SPY -23.9%) |
| G4 | G1 to G3 at 10 bps per side | **fail** (G2 and G3 fail again) |
| G5 | best three months set to zero, still above SHY | **pass**: 5.85% vs 1.80% |

## Strategy and benchmarks

| | Annual return | Sharpe (excess of SHY) | Max drawdown (month-end) | Annual return, best 3 months zeroed |
|---|---|---|---|---|
| xtrend_v1 | 8.37% | 0.585 | -18.9% | 5.85% |
| B1, 60/40 SPY/IEF | 9.15% | 0.769 | -20.4% | 6.79% |
| B2, SPY held | 14.22% | 0.827 | -23.9% | 10.51% |
| B3, equal weight, 10 ETFs | 8.96% | 0.685 | -21.0% | 6.56% |
| Cash, SHY | 1.80% | — | -5.4% | 1.38% |

At 10 bps per side: xtrend_v1 8.06% a year, Sharpe 0.561, drawdown -19.2%; the benchmarks
barely move.

Calendar-year returns of xtrend_v1 (2017 from February, 2026 to 27 November): 2017 +19.5%,
2018 -10.6%, 2019 +7.8%, 2020 +15.1%, 2021 +17.1%, 2022 -9.6%, 2023 +9.3%, 2024 +16.2%,
2025 +26.4%, 2026 -2.1%.

Months in which each symbol was held (out of 118; a symbol counts once per month, so two SHY
slots in the same month count once, which is why the counts sum to 346 rather than 354): QQQ 74, GLD 50, SPY 37, EEM 37, DBC 36, IWM 33,
VNQ 25, EFA 22, TLT 17, SHY 10, IEF 5. Turnover: 5.67 times the portfolio a year (bought plus
sold, initial purchase included).

## What the numbers can and cannot say

- The Sharpe difference with B1 is -0.18, with a descriptive 90% interval of -0.59 to +0.31
  (moving-block bootstrap, block 6 months, 10,000 resamples, seed 20261130). The data cannot
  separate the two, but the point estimate is against the rule, and the rule had to be at least
  as good as 60/40 to pass.
- Minimum track record for xtrend_v1's own Sharpe to exceed 0 at 95% confidence: about 101
  months, against 118 available.
- The rule's two losing full years were 2018 (-10.6%) and 2022 (-9.6%). Its maximum drawdown,
  -18.9%, was close to 60/40's -20.4%, so it did not deliver the crash protection G3 asked for.
- Development evidence only: the history of these asset classes is public knowledge.

## Account view (same decisions, not a gate)

| Profile | Caps | Annual return | Max drawdown (month-end) |
|---|---|---|---|
| `5k` | at most 25% per symbol, at most 75% gross | 6.35% | -14.5% |
| default | at most 5% per symbol, at most 20% gross | 1.31% | -3.0% |

The caps are ceilings, not the exposure held. Target weights are combined by symbol first, so
with three distinct symbols the `5k` view invests 75% and the default view 15%; when empty slots
collapse into one SHY weight, fewer symbols means less invested. The rest earns nothing.

The allocation risk profile (proposal, owner decision) is moot for this rule, since it failed.

## Disclosure

One rule, one parameter set, one run. The forward SIM ledger is not started, because the rule did
not pass development.
