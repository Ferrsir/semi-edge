# 1-minute data validation, 2019-01-02..2022-12-30

Command: `python run_validation.py <data_dir>  (semiedge.research.minute_validation, discovery block)`

| Symbol | Present / expected minutes | Missing | Zero volume | Flat, low volume | Sessions without bars | Sessions under 95% | Probable halts | SHA-256 (first 16) |
|---|---|---|---|---|---|---|---|---|
| NVDA | 391,796 / 391,860 | 64 | 0 | 0 | 0 | 0 | 0 | `9fa94d0112ede30c` |
| AMD | 391,804 / 391,860 | 56 | 0 | 0 | 0 | 0 | 0 | `e2402374d77dbaee` |
| AVGO | 385,991 / 391,860 | 5,869 | 0 | 0 | 0 | 67 | 0 | `432abba8cc07d801` |
| MU | 391,803 / 391,860 | 57 | 0 | 1 | 0 | 0 | 0 | `bb0ea0def974b8c7` |
| MRVL | 391,473 / 391,860 | 387 | 0 | 299 | 0 | 0 | 0 | `644e8a4269af4cd4` |
| INTC | 391,804 / 391,860 | 56 | 0 | 0 | 0 | 0 | 0 | `e442c9f7a834135b` |
| TSM | 390,563 / 391,860 | 1,297 | 0 | 357 | 0 | 3 | 17 | `cf03ed068ab664af` |
| ASML | 283,279 / 391,860 | 108,581 | 0 | 53,149 | 0 | 986 | 3412 | `76df33d631099b93` |
| AMAT | 391,700 / 391,860 | 160 | 0 | 97 | 0 | 0 | 0 | `d0aa67b8e9388eb5` |
| LRCX | 380,918 / 391,860 | 10,942 | 0 | 0 | 0 | 192 | 4 | `60775d9574b73067` |
| KLAC | 375,062 / 391,860 | 16,798 | 0 | 0 | 0 | 293 | 10 | `88f162658809c26c` |
| CDNS | 366,205 / 391,860 | 25,655 | 0 | 18,103 | 0 | 461 | 44 | `21667859e9cc0508` |
| SNPS | 310,591 / 391,860 | 81,269 | 0 | 47,226 | 0 | 927 | 993 | `65aaf96e82419faa` |
| ANET | 346,844 / 391,860 | 45,016 | 0 | 589 | 0 | 599 | 363 | `0e66352da79f677e` |
| VRT | 262,791 / 391,860 | 129,069 | 0 | 25,252 | 54 | 726 | 2544 | `cb312b59b9522f5b` |
| SMCI | 173,055 / 391,860 | 218,805 | 0 | 0 | 260 | 990 | 6516 | `2c7276f7a6520c9a` |
| SMH | 389,861 / 391,860 | 1,999 | 0 | 1,402 | 0 | 14 | 1 | `5b2f821ead59237d` |
| SOXX | 350,507 / 391,860 | 41,353 | 0 | 3,853 | 0 | 586 | 330 | `fe144ea07ba48ae4` |
| QQQ | 391,804 / 391,860 | 56 | 0 | 0 | 0 | 0 | 0 | `15b5d1955471d7c9` |
| SPY | 391,799 / 391,860 | 61 | 0 | 0 | 0 | 0 | 0 | `64e72a64fd1de9eb` |

## Reading this table

- A missing minute is a minute with no SIP bar (no qualifying trade) or a placeholder bar. For
  the thinly traded names in 2019-2022 (SMCI, VRT, ASML, SNPS, ANET, CDNS, SOXX) most missing
  minutes are minutes without a trade, not data loss.
- "Probable halts" applies the plan's rule (5+ consecutive missing minutes while 75% of peers
  trade). For thinly traded names it mostly counts quiet stretches, not exchange halts; it is a
  coverage measure, not a halt list.
- No statistic of any lead-lag stage had been computed when this report was produced. It reads
  bar presence and volume only.
