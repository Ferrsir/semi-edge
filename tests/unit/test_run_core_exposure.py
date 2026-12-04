"""Offline baseline runner fails closed before touching credentials or scoring inputs."""

from datetime import date
from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest

from semiedge.data.schema import DataSource
from semiedge.research import run_core_exposure as runner


def _clean_git(*args):
    return CompletedProcess(args, 0, stdout="" if args[0] == "status" else "f" * 40)


@pytest.mark.parametrize(("code", "output"), [(128, ""), (0, " M src/semiedge/example.py")])
def test_git_failure_or_dirty_engine_refuses_before_data(monkeypatch, tmp_path, code, output):
    monkeypatch.setattr(runner, "_git", lambda *args: CompletedProcess(args, code, stdout=output))
    with pytest.raises(ValueError, match="committed and unmodified"):
        runner.run(tmp_path, date(2024, 1, 2), date(2024, 1, 3), "offline test")


def test_missing_required_input_refuses_instead_of_using_other_adjustment(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "_git", _clean_git)
    other = tmp_path / "raw/bars/daily/feed=sip/adjustment=all/SPY.parquet"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"not a permitted split-adjusted input")
    with pytest.raises(ValueError, match="missing required input: SPY"):
        runner.run(tmp_path, date(2024, 1, 2), date(2024, 1, 3), "offline test")


def test_synthetic_provenance_is_rejected_before_scoring(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "_git", _clean_git)
    path = tmp_path / "raw/bars/daily/feed=sip/adjustment=split/SPY.parquet"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"mock storage")
    monkeypatch.setattr(
        runner.ParquetBarStore,
        "read",
        lambda *args, **kwargs: SimpleNamespace(source=DataSource.SYNTHETIC),
    )
    with pytest.raises(ValueError, match="verified Alpaca source required"):
        runner.run(tmp_path, date(2024, 1, 2), date(2024, 1, 3), "offline test")


def test_future_end_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "_git", _clean_git)
    with pytest.raises(ValueError, match="completed session"):
        runner.run(tmp_path, date(2024, 1, 2), date(2099, 1, 1), "offline test")


@pytest.mark.parametrize("field", ["commission_per_share", "commission_per_order", "sell_fee_rate"])
def test_nonzero_fees_are_refused_before_data(monkeypatch, tmp_path, field):
    monkeypatch.setattr(runner, "_git", _clean_git)
    costs = runner.load_backtest_settings(runner.ROOT / "config").costs
    monkeypatch.setattr(
        runner,
        "load_backtest_settings",
        lambda *_: SimpleNamespace(costs=costs.model_copy(update={field: 0.01})),
    )
    with pytest.raises(ValueError, match="zero commissions and fees"):
        runner.run(tmp_path, date(2024, 1, 2), date(2024, 1, 3), "offline test")


def test_store_path_mismatch_is_refused_before_read(monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "_git", _clean_git)
    monkeypatch.setattr(runner.ParquetBarStore, "_path", lambda *_: tmp_path / "wrong.parquet")
    with pytest.raises(ValueError, match="store read path"):
        runner.run(tmp_path, date(2024, 1, 2), date(2024, 1, 3), "offline test")
