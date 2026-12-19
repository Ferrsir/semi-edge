# SEMI-EDGE

Semiconductor research and **paper-trading-only** platform under development. Live trading is
prohibited in code, config and policy.

## Status (2026-12-18)
"Tested" means covered by the offline suite in CI (`3,212` passed, `2` skipped at `4986131`). Nothing is deployed for automated trading, **no strategy clears all of its required tests** (`dip_v1` passed its own holdout, then failed replication), and no result here is evidence of a trading edge.

Following the 2026-12-18 audit pivot (**Milestone #13: EPIC 13 — Factor Ranker v1 & Paper Bot Pivot**), intraday OHLCV, ML meta-labeling, consensus peer-earnings, and price-only collection tracks are archived. Current focus is bugfixing (`#229`, `#281`–`#283`), the pre-registered quarterly factor baselines proposed in PR `#288` (`factor_etf_v1`: QUAL/VLUE/MTUM with an SHY trend brake, the primary `$5k` baseline; `factor_ranker_v2`: sector-neutral CbOP + EBIT/EV + MOM_12_7 R&D challenger; `factor_ranker_v1` is superseded, pre-returns; implementation `#284`–`#285`, `#291`), and a quarterly Alpaca Paper rebalancer (`#213`, `#286`–`#287`). The factor specs are `PROPOSED`, have no results, and paper deployment is blocked on an owner risk-profile decision (`#286`).

| Area | Module | State |
|---|---|---|
| Configuration, paper-only safety guards | `semiedge.config`, `semiedge.safety` | implemented, tested |
| Read-only paper account snapshot, SIM gateway | `semiedge.broker` | implemented, tested (#39, #164); Alpaca-only |
| Data layer: calendar, sources, Parquet store, validation, splits | `semiedge.data` | implemented, tested (#36, #45, #61, #77); `sec_edgar.py` planned (#284) |
| Indicators, `momentum_v1` (retired), `core_exposure_v1`, sizing | `semiedge.indicators`, `.strategy`, `.risk` | implemented, tested; `#229` (F-1116/F-1117) open |
| Signal report + CLI | `semiedge.reporting`, `semiedge.cli` | implemented, tested (#50) |
| Backtest engine, metrics, strategy replays | `semiedge.backtest` | implemented, tested; `#281` (P1 `core_exposure.py` lookahead) and `#282` (P2 hardening) open |
| Risk manager, SQLite state store | `semiedge.risk.manager`, `semiedge.state` | implemented, tested (#69, #78, #167) |
| Trading dashboard, earnings calendar | `semiedge.dashboard`, `semiedge.data.earnings` | implemented (#82/#100/#109/#117/#120, #88); `TSM` blocked on Finnhub `2330.TW` |
| Research archive (H1/H4b/H5/H6/H6b/PEAD/peer/price-only) | `semiedge.research` | failed/blocked/archived; see `docs/research/STRATEGY_REGISTRY.md` |
| Execution (`OrderManager`, rebalancer), reconciliation, scheduler, alerts, deploy | `semiedge.execution` | **not built yet** (only `client_ids.py`, 96 LOC; `#21`–`#27`, `#213`, `#287`) |

See [project brief](docs/PROJECT_BRIEF.md), [architecture](docs/ARCHITECTURE.md), the agent
rules in [AGENTS.md](AGENTS.md), task board in [BOARD.md](BOARD.md), strategy outcomes in
[STRATEGY_REGISTRY.md](docs/research/STRATEGY_REGISTRY.md), [engineering policy](docs/governance/ENGINEERING_POLICY.md),
[testing](docs/TESTING.md) and [setup status](docs/governance/ENGINEERING_SETUP_REPORT.md).

## Offline data pipeline

Validate CSV daily bars and write a provenance-labeled Parquet snapshot without account credentials:

```powershell
uv sync --locked --system-certs
New-Item -ItemType Directory -Force data/fixtures
uv run python -m semiedge.data.fixture_ingest tests/fixtures/offline_bars.csv --symbol NVDA --as-of 2024-01-03 --output data/fixtures/NVDA-example.parquet
```

The example is hand-written fixture data, not actual NVDA prices. Existing output files are never overwritten. See the [input contract and limitations](docs/specifications/offline-ingestion.md) before importing your own CSVs. This command does not generate signals or authorize orders.
