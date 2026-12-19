# Configuration directories

`config/` is the base configuration. Each subdirectory is an **overlay** (it holds an
`overlay.yaml` with `base: ..`): a file the overlay does not contain is read from `config/`
(`semiedge.config.loader.resolve_config_file`, #283). A directory without that marker is never
resolved elsewhere, so a missing file stays an error.

| Directory | Overlay files | Purpose |
|---|---|---|
| `forward` | `universe.yaml` | data fetch for the `trend_v1` forward ledger (U80 + Y60) |
| `h6` | `universe.yaml` | U60H, the frozen H6/PEAD universe |
| `u80` | `universe.yaml` | U80, the frozen swing/trend universe |
| `x60` | `universe.yaml` | X60, frozen non-tech control |
| `y60` | `universe.yaml` | Y60, frozen volatile-growth universe |
| `xtrend` | `universe.yaml`, `app.yaml` | xtrend_v1 (adjustment `all`) |
| `xtrend-split` | `universe.yaml`, `app.yaml` | xtrend_v1 split-adjustment check |

Risk limits (`risk.yaml`, `risk_5k.yaml`), `backtest.yaml`, `earnings*.yaml` and
`strategies/` exist only in `config/`. `tests/unit/test_config_overlays.py` pins the parsed
configuration of every directory.

## Frozen universes keep delisted names

`u80`, `y60`, `x60` and `h6` are inputs of already-recorded results (`docs/results/`) and of the
frozen price-collection manifest (`docs/research/evidence/price-collection-inputs-275.json`).
They are not edited, so they still list names that have since been acquired, renamed or are
pending M&A (survivorship bias is part of those records):

- `QRVO` (u80): acquired by SWKS, delisted 2026-10-05.
- `PSTG` (u80): renamed Everpure, ticker `P` since 2026-04-17.
- `ROKU`, `CFLT`, `EA` (y60): delisted in 2026.
- `BILL` (y60), `NSC` (h6): pending cash M&A (checked 2026-12-19). `SLAB`, `SYNA`, `VECO` are
  flagged too but are in no config file.

Only `forward/universe.yaml` (an operational list for extending the cache) was cleaned. New
factor runs must start from a fresh universe that excludes these names; this is not a change to
any strategy rule.

## Frozen hashes

The frozen price-collection manifest hashes every file under `config/`, including the old
duplicated copies and the old `config/backtest.yaml` (mixed CRLF). That manifest is tied to its
commit (its engine hash covers `src/`); its hashes are historical and are not rewritten.
