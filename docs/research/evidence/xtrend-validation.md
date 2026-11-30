# xtrend_v1 data validation (no statistic computed)

Rules frozen at `421faf4` (PR #197 merged) before any bar of IWM, EFA, EEM, VNQ, TLT, IEF, GLD,
DBC or SHY was fetched. Fetched 2026-11-30 from Alpaca SIP daily (read-only), then validated with
`python -m semiedge.research.run_xtrend --data-dir data --output data/reports/xtrend/validation-only --validate-only`.

Commands (run from the main checkout so the local `.env` credentials load):

```
semiedge data fetch --config-dir config/xtrend --symbols SPY QQQ IWM EFA EEM VNQ TLT IEF GLD DBC SHY --start 2016-01-04 --end 2026-11-27
semiedge data fetch --config-dir config/xtrend-split --symbols GLD TLT --start 2016-01-04 --end 2026-11-27
```

## Validation

- Sessions in the sample (XNYS, 2016-01-04..2026-11-27): 2742; every one present for all 11 symbols (SPY 2742, QQQ 2742, IWM 2742, EFA 2742, EEM 2742, VNQ 2742, TLT 2742, IEF 2742, GLD 2742, DBC 2742, SHY 2742).
- Placeholder bars: none (the run stops on any). All OHLC prices finite and positive.
- GLD: dividend-adjusted and split-adjusted closes compared on 2742 sessions; maximum relative difference 0 (limit 1e-6).
- TLT: ratio of dividend-adjusted to split-adjusted close, last over first session: 1.3590 (must exceed 1.05).

## Files (SHA-256)

| File | Source / feed / adjustment | Fetched (UTC) | Rows | First | Last | SHA-256 |
|---|---|---|---|---|---|---|
| `all/SPY` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `31877063c63ee2b010096ccee0797dad81893a1ab9d15580a76689a9e7503d3c` |
| `all/QQQ` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `8547e52534451ef72696d57e20a66a5117558407d222d4fd93b369193b7ba21d` |
| `all/IWM` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `7a17e46fd9025460b45567db373bf03b8b9d6d9d86e086669d4acce0adac5c04` |
| `all/EFA` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `a2e634b3abf2c999f4d5c2f5f88affb86b9da6a85cc633d9e6a01abb7d56821d` |
| `all/EEM` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `e642c642fa6e92a51f4c47bd880ad9430a86e6b5301e1ea0c0aaeffa267cc1c7` |
| `all/VNQ` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `9c10b5216b232e3613f430bba815efca1c7f1dc8529d4fd9aa5269b48a3af4bf` |
| `all/TLT` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `45942f973a6140a2d57dc0a4af8f76f014b4bd4cc77854d13a9bfdedfff72172` |
| `all/IEF` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `8a2653933470de085b86b1a8234803875da1751c12cccfbc3fdbe9bf93da1953` |
| `all/GLD` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `6b16ee93bfb93183e8089e0b8e246daa591cdcf659d6ea5022b1ea3816f9911a` |
| `all/DBC` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `1171b8413daafe157a601a1b784dde7bda158ee546b3a153ce6c707cc4b62a25` |
| `all/SHY` | alpaca / sip / all | 2026-11-30T14:29:55 | 2742 | 2016-01-04 | 2026-11-27 | `0dfd12762aa5812275aebafeed2e7a944a1622a78ce0cf31d6fb49444f05fe06` |
| `split/GLD` | alpaca / sip / split | 2026-11-30T14:30:08 | 2742 | 2016-01-04 | 2026-11-27 | `b1883d2ad4eb1c3b5e53c7f1a563d785869162c4a8e5d781aabdb875824299fc` |
| `split/TLT` | alpaca / sip / split | 2026-11-30T14:30:08 | 2742 | 2016-01-04 | 2026-11-27 | `d747e9eea5044cf59e1fcf147a1ff54b529377e9e898ab1c2d397ea41efd6108` |
