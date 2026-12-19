# SEMI-EDGE `$5,000` Baseline Master Plan & TODO List

Created **2026-12-19** under **Milestone #13 (`EPIC 13 — Factor Ranker v1 & Paper Bot Pivot`)**.
**Paper trading only.** Live trading is prohibited in code, config, and policy (`AGENTS.md` rule 1).

---

## Architecture (Two Clean Tracks, One Shared Evaluator)

```text
Track 1 (PRIMARY $5k Baseline)          Track 2 (R&D Single-Stock Challenger)
  factor_etf_v1                            factor_ranker_v2
  QUAL + VLUE + MTUM + SHY (SMA-200)       CbOP + EBIT/EV + MOM_12_7 (Top-30/60)
  Data: $0 Alpaca SIP (adj=all)            Data: $0 Alpaca (all+raw) + SEC FSDS
  Rebalance: Quarterly (4x/yr)             Rebalance: Quarterly (4x/yr)
            \                                /
             ▼                              ▼
        src/semiedge/backtest/portfolio_rebalance.py
        (total return, SHY cash, turnover, 2026 SEC/TAF/CAT fees,
         OLS Jensen's α w/ Newey-West HAC, circular block bootstrap)
                         │
                         ▼
        [Gate] Paper Bot: src/semiedge/execution/rebalancer.py (#287)
        (Alpaca Paper ONLY, time_in_force="day" fractional,
         sells-before-buys, client_order_id <= 48, slippage logger)
```

---

## Ordered TODO Checklist (Exact Build, Test & Validation Order)

### Phase 0 — Governance & Spec Freeze (PR #288 + #290)
- [x] Deep audit of repo, dead strategies, GitHub issues (`39 -> 29`), Dependabot triage (`#279` fixes all 30 alerts).
- [x] Pre-registered specs committed *before* any returns: [`factor_etf_v1.md`](../specifications/factor_etf_v1.md), [`factor_ranker_v2.md`](../specifications/factor_ranker_v2.md) (superseding `factor_ranker_v1.md`).
- [ ] **Aurora / Owner:** Merge `#279` (clears all 30 `filelock` dev alerts), `#225`, `#226` (after rebase), **`#288`**, and **`#290`**.

### Phase 1 — Fix Real Bugs & Clean Configs (Before Any Data Run)
- [ ] **`#229`** — Apply F-1116 (`risk/manager.py` pending order validation) and F-1117 (`dashboard/desk.py` armed-stop count) from closed PR `#231`.
- [ ] **`#281` (P1)** — Fix intrabar lookahead in `core_exposure.py:90-147` (line `112` pre-entry cash leak + causal `clock` tags; inherited by `peer_native_*`).
- [ ] **`#282` (P2)** — Patch legacy backtest hardening (`dip.py`, `intraday*.py`, `skill_follow.py:380-382`, `orb_inplay.py:60-74`, `h4b/h5/h6` NaN→0).
- [ ] **`#283` (Chore)** — Remove delisted `QRVO`, `CFLT`, `EA`, `ROKU`; rename `PSTG -> P`; document `TSM` Finnhub block; normalize 8 `config/**/backtest.yaml` from CRCRLF to LF; collapse 7 duplicate `config/*` dirs; *(owner-approved)* expand `INDEX_ETFS_WITHOUT_EARNINGS` to `SMH, SOXX, EFA, EEM, VNQ, TLT, IEF, GLD, DBC, SHY`.

### Phase 2 — Skeleton & Backtest Track 1 (`factor_etf_v1`, `$0/mo`, ~1–2 days)
- [x] Pure deterministic skeleton + unit tests: `strategy/factor_etf_v1.py`, `strategy/factor_ranker_v2.py`, `backtest/portfolio_rebalance.py` (skeleton PR).
- [ ] **Owner (Windows PC w/ `.env`):** Fetch Alpaca SIP `adjustment=all` daily bars (`2016-01-04` to latest full month-end) for `QUAL, VLUE, MTUM, SHY, SPY, IEF` with SHA-256 manifest.
- [ ] **Aurora:** Add tiny CLI runner calling `factor_etf_v1` + `portfolio_rebalance` and run **Variant S** vs **Variant T** vs `SPY` / `60/40` / `SHY` **once** (no tuning!). Commit result to `docs/results/factor_etf_v1.md`.
- [ ] Apply the frozen outcome rule in [`factor_etf_v1.md`](../specifications/factor_etf_v1.md) §5: gates 1–2 per variant; among passers, Variant T iff `(|DD_S| − |DD_T|)/|DD_S| >= 0.25` AND Sharpe `>= 85%` of Variant S, else Variant S; exactly one passer → that one; **neither passes → no paper deployment, archive.**

### Phase 3 — Paper Bot Activation (Weeks 2–3, `$0/mo`, Real Slippage Data!)
- [ ] **Owner (`#286`, HUMAN APPROVAL REQUIRED):** Approve separate `config/risk_factor.yaml`:
  - Suggest for `factor_etf_v1`: `max_positions: 4`, `max_position_pct: 0.40`, `max_gross_exposure_pct: 1.0`, `drawdown_halt_pct: 0.20` (for `factor_ranker_v2` later: `max_positions: 35`, `max_position_pct: 0.06`).
  - **These values exceed the current `src/semiedge/safety/limits.py` ceilings** (`max_position_pct 0.25`, `max_positions 4`, `drawdown_halt_pct 0.05`; Variant S alone needs `1/3` per sleeve). A yaml alone cannot grant them: raising a ceiling is restricted and **needs an explicit owner decision in `#286`** (ground rule 2). Until then `factor_etf_v1` cannot run under the current limits and paper activation stays blocked.
  - Keep `allow_leverage/short_selling/options/extended_hours: false`.
  - Keep `src/semiedge/safety/limits.py` and `config/risk.yaml` / `config/risk_5k.yaml` untouched until explicitly approved.
- [ ] **Aurora (`#287`):** Build `src/semiedge/execution/rebalancer.py`:
  - **ONLY** `create_paper_trading_client` (`AGENTS.md` rule 1).
  - **`time_in_force="day"` ONLY** (never `opg` with fractional!).
  - Runtime `asset.tradable and asset.fractionable` check; `qty` (9 dec) OR `notional >= $1.00` (2 dec); sells before buys; deterministic `client_order_id <= 48` chars; partial-fill + `429` retry handling.
  - Persistent slippage logger (`ref_open_or_mid`, `fill_price`, `slippage_bps`, estimated live SEC/TAF/CAT).
- [ ] Run **minimal scheduler + alert** (`#24`, `#26`) executing quarterly paper rebalance (plus optional monthly/weekly dry-run health checks). Log first real paper fills!

### Phase 4 — Optional R&D Challenger (`factor_ranker_v2`, `$0/mo`, Weeks 3–5)
- [ ] **Aurora (`#284`):** Implement `src/semiedge/data/sec_edgar.py` (FSDS `YYYYqN.zip`, `2014q1+`, exact verified rules from [`sec_edgar_tag_mapping.md`](../research/sec_edgar_tag_mapping.md)).
- [ ] **Owner:** Fetch Alpaca SIP `adjustment=all` + `adjustment=raw` daily bars for clean 350–500 US-GAAP `10-K/10-Q` universe (`factor_universe_2026.md`, excluding `20-F`, `SIC 6000–6999`, `V/MA/PYPL`, pending cash M&A).
- [ ] **Data-quality gate (BEFORE any returns!):** `>= 75%` 3-pillar coverage, `0` future `filed_date` violations, `5/5` manual 10-K/10-Q spot checks (`NVDA, AMD, MU, TXN, JPM`).
- [ ] **Aurora (`#285`):** Wire CLI runner over `factor_ranker_v2.py` + `portfolio_rebalance.py`, run **once**, record `docs/results/factor_ranker_v2.md`.
- [ ] **Decision Gate** (exhaustive; see [`factor_ranker_v2.md`](../specifications/factor_ranker_v2.md) §6):
  - **Anything other than Screening PASS** (all of gates 1–5), including `1.0 <= t < 1.5`, a `15 bps` miss, turnover `> 120%/yr` or a non-positive `Top-30 − Bottom-30` spread → **no Sharadar purchase; archive; stay on `factor_etf_v1` (saved `$499/yr`).**
  - **Screening PASS** → *only then* is **Sharadar Full History (`$499/yr`, `1998–2026`, delisted included)** eligible for a survivorship-free confirmation (`t >= 2.0`), and only with **explicit owner approval of the spend**.

### Phase 5 — Forward Paper Verification & Live-Money Gate (6–12 Months)
- [ ] Paper-run `factor_etf_v1` (and `factor_ranker_v2` only if it cleared Phase 4 + Sharadar) for **6–12 clean months**, tracking realized slippage, partial fills, tax lot implications (**Roth/IRA vs taxable**), and outages.
- [ ] **Before ANY real money** (`#31`, outside current repo scope): complete live-readiness review, confirm account type/tax drag, and verify broker-side regulatory fees. **Live trading is not authorized by this plan**: it is prohibited in code, config and policy, and any change would first need an owner amendment to `AGENTS.md` rule 1.
  - **Reality reminder:** At `$5,000`, `+3%/yr` net edge is `~$150/yr` — the real payoff is a **proven, scalable, low-maintenance system** ready for larger capital.
