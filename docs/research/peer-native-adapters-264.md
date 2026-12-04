# Native peer adapters, pre-outcome engineering record

Contract commit7d741df preceded implementation and any real peer outcomes. No
historical price load, real label, fit, order, or PEAD change has occurred.

The adapters build causal common opportunities, replay native exits/caps/risk and
provide isolated executable-counterfactual labels to the existing fitter type.
They preserve explicit unfilled/risk/data/incomplete dispositions and receipt/
feature information clocks. Labels do not claim fills in a shared portfolio or
become realized ledger outcomes. Missing entry data is a missing outcome; malformed
partial OHLC is a bundle validation error before fills, not a completed trade.

Account adapters report four model arms, zero-interest cash and unchanged ETF
replay with once-only data expenses. All seven arms are assembled only when SMH
can match known open/close intervals within unchanged caps. A daily peer stop does
not identify an exact simultaneous SMH quote: the matcher reports unavailable.
It also refuses capital/25%-position mismatches. No quote or risk exemption is
invented. Unfunded expenses explicitly abort accounting rather than being waived.

Quarter fits retain the same training/embargo boundaries; partial final intervals
honor the frozen exclusive2026-11-28 end. Source/journal prerequisites #260/#262
still block all real consumption, even when synthetic accounting is complete.

Reproduce synthetic validation:

```powershell
uv sync --locked --group research --extra dashboard
uv run --no-sync pytest -q tests/unit/test_peer_native_replay.py tests/unit/test_peer_meta_evaluation.py
uv run --no-sync pytest -q
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
uv run --no-sync mypy
```

Final counts and local Claude Pro CLI verdicts are recorded on PR266. An
unavailable benchmark prevents a complete model-performance comparison.
