# core_exposure_v1: descriptive baseline replay

2026-12-03, issue #233 (child of #213). **Provisional engine output, pending cross-provider
review. This baseline has no alpha/pass gate.** No parameter, risk limit, window or reset rule
was changed after the result. The merged specification predates the run.

> **Superseded engine (#281, 2026-12-19).** The figures below were produced by the engine at
> `9852c62`, before the #281 fix (F-1190/F-1191 in `AUDIT_REPORT.md`). That engine let a held
> position's later intrabar stop or target pay for, or make room for, an entry at the same
> session's open. The correction changes only causal ordering and fill-clock labels, not any
> rule, parameter, window or risk limit. The numbers below are kept as the original record and
> are **not** a result of the current engine. They have not been rerun: the input snapshot is
> local to the owner's machine and no market data was read for the fix. **Owner action:** rerun
> from a clean, up-to-date `main` with the same identified snapshot (check its three SHA-256
> hashes below first), with a new output filename because the runner refuses to overwrite:
>
> ```powershell
> .venv/Scripts/python.exe -m semiedge.research.run_core_exposure --data-dir C:/Users/ferri/projects/semi-edge/data/core-exposure/2026-12-03 --start 2016-01-04 --end 2026-12-02 --output C:/Users/ferri/projects/semi-edge/data/reports/core-exposure/2026-12-19-baseline-post-281.json
> ```
>
> Record the new engine commit, report SHA-256 and the metrics table alongside, not over, the
> original figures. Until then, cite this result only as pre-#281.

## Reproduce

From the isolated `feature/233-core-replay` worktree, with its locked environment and the
identified local Alpaca snapshot:

```powershell
.venv/Scripts/python.exe -m semiedge.research.run_core_exposure --data-dir C:/Users/ferri/projects/semi-edge/data/core-exposure/2026-12-03 --start 2016-01-04 --end 2026-12-02 --output C:/Users/ferri/projects/semi-edge/data/reports/core-exposure/2026-12-03-baseline.json
```

The runner refuses to overwrite output. For an independent rerun, use a new output filename.
It refuses uncommitted engine/config changes, unavailable input symbols, wrong provenance,
wrong adjustments, insufficient date coverage or a future end. This is an offline replay;
it loads no credentials and submits no orders. It requires the exact local input snapshot,
which is not committed to this public repository. Hashes below identify it; they are not a
claim that every reader has access to those files.

The original report records engine commit `9852c62` (before a subsequent board-only merge).
Report SHA-256: `25994eda1e3324d0cbd87dcb96452857c9f5f5822feac6d0b657b9f375109fc1`.

Review provenance check: `git diff --stat 9852c62 c727e33 -- src/semiedge config
pyproject.toml uv.lock docs/specifications/core_exposure_v1.md` has no output.
The reviewed pre-fix engine/config therefore matches the original report. Subsequent
review changes add synthetic halt regressions and refusal guards for nonzero fees
and a mismatched store path; they do not replace or recalculate this frozen result.
The original command and engine commit above remain the reproduction authority.

## Data and fixed assumptions

- SPY, QQQ, IWM; Alpaca SIP **split-adjusted price-return** daily bars, no dividends.
- Fresh isolated snapshot fetched through the existing Alpaca adapter on 2026-12-03.
  Original research caches and the frozen PEAD inputs were not replaced.
- Each symbol has 2,745 rows for 2,745 XNYS sessions, 2016-01-04 through 2026-12-02;
  the pre-outcome feature audit found zero missing/invalid daily bars.
- $5,000 initial capital; unchanged `config/risk_5k.yaml`; 10 bps adverse slippage per side;
  existing backtest commission/fee settings (zero); whole shares.
- SMA200/ATR14 and native stops/target exactly as specified. The initial data has no prior
  warm-up history; entries wait until the required complete history exists.
- Full approved quantity at the next open only if its slipped price is at/below the precomputed
  limit. No resizing after observing the fill. Per-entry limits reserve aggregate gross capacity.
- Stops first on a daily-bar stop/target tie; gap exits at the open; both exits incur slippage.
  An entry through a protective level carries a persistent sell intent to a later available open.
- Drawdown halt latches until a human reset. There is **no simulated discretionary reset**.
- Ending open positions would be marked at the close, without forced-liquidation costs.
  This particular baseline run ended with no open positions.

| Symbol | SHA-256 of input Parquet |
|---|---|
| SPY | `a3b2212707b67856a612a15c30c5adcba4372ba6fe5fb5d2d1b149e2e87f8a28` |
| QQQ | `9393f98d3faf57215330edfb17da934825f8084f230a853a09a85689f6268e08` |
| IWM | `04bb8ae29dda24bd58aa2df9e063ce555668116a4496c3c2dd192737bf819b75` |

## Result of the command above

| Metric | Frozen baseline | Buy 75% SPY, hold |
|---|---:|---:|
| Ending equity | $5,900.33 | $14,687.05 |
| Net price return | +18.01% | +193.74% |
| CAGR (252 sessions/year) | 1.53% | 10.40% |
| Maximum close-equity drawdown | -5.69% | -27.84% |
| Entries / closed trades | 57 / 57 | 1 / 0 |
| Halt events | 12 | 0 |
| Average marked gross exposure | 11.29% | 82.38% |

The comparator invests 75% of **initial** capital in whole SPY shares and leaves the rest in
cash. It is not rebalanced; its exposure drifts as SPY changes. It is an unfiltered buy-and-hold
reference, not another strategy constrained to the baseline's daily loss/drawdown halts. Its
terminal position is marked, not sold. The exposure difference is material to the comparison.

## Interpretation

The baseline's drawdown halt latched on **2018-10-18**, after 11 earlier daily-loss halt events.
Its last entry was 2018-10-17. Subsequent new entries were rejected, while existing positions
continued through their exits. Much of this long backtest therefore describes holding cash,
not continuous participation by the signal rule. The maximum realized close-equity drawdown can
exceed the 5% entry-halt trigger before new entries stop; a trigger is not a guaranteed loss cap.

This explains the low exposure and low full-period CAGR. It would be misleading to present
the lower drawdown as evidence of selection alpha, or silently reset the halt to improve the
return. A different reset policy would require its own prospective specification and owner
risk decision. None was made here.

The results exclude dividends and fixed data/software expenses. They do not establish an edge,
a passing forward test, restart-safe SIM operation, or paper readiness. Daily OHLC cannot
resolve intrabar execution order beyond the conservative tie rule. Implementation is in its
own PR and requires Claude review before merge.

## Validation

Synthetic tests cover 200-session warm-up, prefix/future poisoning, missing/invalid bars,
exact arithmetic at price ceilings, rejection rather than resizing of a gap-up entry,
favourable full-quantity fills, stop/target ties, gap-target slippage, trailing stops,
persistent exits through missing bars, independent halts, portfolio-wide pending capacity,
determinism and runner provenance/refusal guards. No real prices are fixtures.

```powershell
.venv/Scripts/python.exe -m pytest -q tests/safety/test_core_exposure.py tests/unit/test_run_core_exposure.py
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/ruff.exe check .
.venv/Scripts/ruff.exe format --check .
.venv/Scripts/mypy.exe
.venv/Scripts/python.exe -m bandit -r src scripts -ll -q
```

The focused selection has 25 passing cases. Full-suite and CI results are recorded in the PR.
