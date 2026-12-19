"""ADR-020: index ETFs have verified "no earnings"; every other symbol keeps R16 fail-closed."""

from __future__ import annotations

from datetime import date

import pytest

from semiedge.risk.index_etfs import INDEX_ETFS_WITHOUT_EARNINGS, IndexEtfAwareEarnings
from semiedge.risk.manager import UnavailableEarningsCalendar
from semiedge.risk.types import EarningsInfo

pytestmark = pytest.mark.safety
D = date(2026, 12, 1)


def test_the_list_is_exactly_the_approved_etfs_and_frozen() -> None:
    expected = {"SPY", "QQQ", "IWM", "SMH", "SOXX", "EFA", "EEM", "VNQ", "TLT", "IEF", "GLD"}
    assert frozenset(expected | {"DBC", "SHY"}) == INDEX_ETFS_WITHOUT_EARNINGS
    assert isinstance(INDEX_ETFS_WITHOUT_EARNINGS, frozenset)


@pytest.mark.parametrize("etf", sorted(INDEX_ETFS_WITHOUT_EARNINGS))
def test_index_etfs_are_verified_without_earnings(etf: str) -> None:
    info = IndexEtfAwareEarnings(UnavailableEarningsCalendar()).next_earnings(etf, D)
    assert info == EarningsInfo(etf, None, True, "index_etf_no_earnings@ADR-020")


@pytest.mark.parametrize("symbol", ["NVDA", "TSM", "spy", "VOO", "TQQQ", "XLK", ""])
def test_everything_else_is_delegated_unchanged(symbol: str) -> None:
    """Stocks, other ETFs and look-alikes still need verified data; unavailable stays so."""
    inner = UnavailableEarningsCalendar()
    got = IndexEtfAwareEarnings(inner).next_earnings(symbol, D)
    assert got == inner.next_earnings(symbol, D)
    assert got.verified is False


def test_delegate_answers_are_passed_through() -> None:
    class Fixed:
        def next_earnings(self, symbol: str, on_or_after: date) -> EarningsInfo:
            return EarningsInfo(symbol, date(2026, 12, 3), True, "test")

    got = IndexEtfAwareEarnings(Fixed()).next_earnings("NVDA", D)
    assert got == EarningsInfo("NVDA", date(2026, 12, 3), True, "test")
