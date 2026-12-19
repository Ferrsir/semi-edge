"""Index ETFs have no earnings (owner decision ADR-020, 2026-11-30, issue #213).

R16 rejects any entry without verified earnings data. An index fund never reports earnings, so for
a short, fixed list of index ETFs the answer "no upcoming earnings" is verified by definition.
:class:`IndexEtfAwareEarnings` gives that answer for exactly these symbols and passes every other
symbol, unchanged, to the real earnings calendar, so R16 stays fail-closed for every stock.

The list is a frozen constant: widening it is a change to this restricted module and needs the
owner. Nothing here changes a risk limit, the risk manager, or the tradable universe.
"""

from __future__ import annotations

from datetime import date
from typing import Final

from semiedge.risk.manager import EarningsCalendar
from semiedge.risk.types import EarningsInfo

__all__ = ["INDEX_ETFS_WITHOUT_EARNINGS", "IndexEtfAwareEarnings"]

INDEX_ETFS_WITHOUT_EARNINGS: Final[frozenset[str]] = frozenset(
    {
        "SPY",
        "QQQ",
        "IWM",
        # #283 (owner approval required): sector, international, real-estate, bond, gold and
        # commodity funds of the factor/ETF universe; none reports earnings.
        "SMH",
        "SOXX",
        "EFA",
        "EEM",
        "VNQ",
        "TLT",
        "IEF",
        "GLD",
        "DBC",
        "SHY",
    }
)
SOURCE: Final = "index_etf_no_earnings@ADR-020"


class IndexEtfAwareEarnings:
    """``EarningsCalendar``: verified "no earnings" for the fixed index ETFs, else delegate."""

    def __init__(self, delegate: EarningsCalendar) -> None:
        self._delegate = delegate

    def next_earnings(self, symbol: str, on_or_after: date) -> EarningsInfo:
        if symbol in INDEX_ETFS_WITHOUT_EARNINGS:
            return EarningsInfo(symbol, None, True, SOURCE)
        return self._delegate.next_earnings(symbol, on_or_after)
