"""Offline SEC EDGAR Financial Statement Data Sets (FSDS) US-GAAP parser (#284).

Parses local quarterly FSDS archives (``YYYYqN.zip``, ``2014q1+``) containing
``sub.txt``, ``tag.txt``, ``num.txt`` (and optional ``pre.txt``) into a typed,
point-in-time table keyed by ``(cik, fiscal_period, accepted_at)`` with full
``(adsh, tag)`` provenance for the ``factor_ranker_v2`` R&D challenger.

This module and its tests perform **zero network calls** and never extract zip
contents to disk. Downloading FSDS archives is a separate, owner-run step.

Owner-run download example (respects SEC ``<= 10 req/s`` fair-access cap; use a
real descriptive ``User-Agent`` with your contact email)::

    mkdir -p data/raw/sec_fsds
    for q in 2014q1 2014q2 2014q3 2014q4; do
      curl -fsSL \\
        -A "SemiEdgeResearch/0.1 (<your-contact-email>)" \\
        "https://www.sec.gov/files/dera/data/financial-statement-data-sets/${q}.zip" \\
        -o "data/raw/sec_fsds/${q}.zip"
      sleep 0.2
    done

Verified schema & US-GAAP rules:
- ``docs/research/sec_edgar_tag_mapping.md``
- ``docs/specifications/factor_ranker_v2.md``
"""

from __future__ import annotations

import io
import math
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Literal
from zoneinfo import ZoneInfo

import pandas as pd

from semiedge.data.splits import SplitEvent

EASTERN_TZ = ZoneInfo("America/New_York")

REQUIRED_ZIP_MEMBERS = ("sub.txt", "tag.txt", "num.txt")
OPTIONAL_PRE_MEMBER = "pre.txt"

REQUIRED_SUB_COLUMNS = (
    "adsh",
    "cik",
    "sic",
    "fye",
    "form",
    "period",
    "fy",
    "fp",
    "filed",
    "accepted",
    "prevrpt",
)
REQUIRED_TAG_COLUMNS = ("tag", "version", "custom", "iord")
REQUIRED_NUM_COLUMNS = (
    "adsh",
    "tag",
    "version",
    "ddate",
    "qtrs",
    "uom",
    "segments",
    "coreg",
    "value",
)
REQUIRED_PRE_COLUMNS = ("adsh", "stmt", "inpth", "tag", "version")

ALLOWED_FORMS = frozenset({"10-K", "10-Q", "10-K/A", "10-Q/A"})
ALLOWED_QTRS = frozenset({0, 1, 2, 3, 4})
ALLOWED_UOMS = frozenset({"USD", "shares"})
PRIMARY_STATEMENTS = frozenset({"BS", "IS", "CF", "EQ"})

BANNED_DECOY_TAGS = frozenset(
    {
        # AMD FY25: +6.01% Gross Profit overstatement if substituted for COGS.
        "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
        # TXN FY25: ~1.9x share count error (includes treasury shares).
        "CommonStockSharesIssued",
        # Misspelled non-existent plural tag (0 rows in 2026q1.zip); official tag is InventoryNet.
        "InventoriesNet",
        # Footnote sub-components, never total inventory.
        "InventoryFinishedGoodsNetOfReserves",
        "InventoryRawMaterials",
        "InventoryWorkInProcess",
    }
)

YTD_ABS_TOLERANCE_USD = Decimal("2000000")
YTD_REL_TOLERANCE = Decimal("0.002")
GROSS_PROFIT_ABS_TOLERANCE_USD = Decimal("1000000")
GROSS_PROFIT_REL_TOLERANCE = Decimal("0.005")
DEFAULT_MAX_STALENESS_DAYS = 180

# Helper component tags for SG&A derivation (used only when combined SG&A is absent).
SGA_SELLING_MARKETING_TAG = "SellingAndMarketingExpense"
SGA_GENERAL_ADMIN_TAG = "GeneralAndAdministrativeExpense"

_DURATION_QTRS = frozenset({1, 2, 3, 4})
_INSTANT_QTRS = frozenset({0})


class SecEdgarError(ValueError):
    """Fail-closed error raised on corrupt archives, schemas, or ambiguous PIT inputs."""


@dataclass(frozen=True)
class MetricSpec:
    """Ordered US-GAAP fallback definition for a single canonical financial field."""

    name: str
    tags: tuple[str, ...]
    uom: str
    iord: str
    qtrs_allowed: frozenset[int]
    additive: bool
    expected_crdr: str | None = None


METRIC_SPECS: Mapping[str, MetricSpec] = MappingProxyType(
    {
        # ------------------------------------------------------------------ Income statement
        "revenue": MetricSpec(
            name="revenue",
            tags=(
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "RevenueFromContractWithCustomerIncludingAssessedTax",
                "Revenues",
                "SalesRevenueNet",
                "SalesRevenueGoodsNet",
                "SalesRevenueServicesNet",
            ),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        "cost_of_revenue": MetricSpec(
            name="cost_of_revenue",
            tags=(
                "CostOfRevenue",
                "CostOfGoodsAndServicesSold",
                "CostOfGoodsSold",
                "CostOfServices",
            ),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        "gross_profit": MetricSpec(
            name="gross_profit",
            tags=("GrossProfit",),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        "sga_expense": MetricSpec(
            name="sga_expense",
            tags=("SellingGeneralAndAdministrativeExpense",),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        "_sga_selling_marketing": MetricSpec(
            name="_sga_selling_marketing",
            tags=(SGA_SELLING_MARKETING_TAG,),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        "_sga_general_admin": MetricSpec(
            name="_sga_general_admin",
            tags=(SGA_GENERAL_ADMIN_TAG,),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        "rd_expense": MetricSpec(
            name="rd_expense",
            tags=(
                "ResearchAndDevelopmentExpense",
                "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost",
            ),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        "operating_income": MetricSpec(
            name="operating_income",
            tags=("OperatingIncomeLoss",),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        # FSDS stores EPS with uom='USD' (NOT 'USD/shares'). Never subtract YTD EPS.
        "eps_diluted": MetricSpec(
            name="eps_diluted",
            tags=(
                "EarningsPerShareDiluted",
                "EarningsPerShareBasicAndDiluted",
            ),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=False,
        ),
        "eps_basic": MetricSpec(
            name="eps_basic",
            tags=("EarningsPerShareBasic",),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=False,
        ),
        # Weighted-average shares (flow). Never mix silently into ending share count or subtract.
        "weighted_avg_diluted_shares": MetricSpec(
            name="weighted_avg_diluted_shares",
            tags=(
                "WeightedAverageNumberOfDilutedSharesOutstanding",
                "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
            ),
            uom="shares",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=False,
        ),
        "weighted_avg_basic_shares": MetricSpec(
            name="weighted_avg_basic_shares",
            tags=("WeightedAverageNumberOfSharesOutstandingBasic",),
            uom="shares",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=False,
        ),
        # ------------------------------------------------------------------ Cash flow statement
        "operating_cash_flow": MetricSpec(
            name="operating_cash_flow",
            tags=(
                "NetCashProvidedByUsedInOperatingActivities",
                "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
            ),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        "depreciation_amortization": MetricSpec(
            name="depreciation_amortization",
            tags=(
                "DepreciationDepletionAndAmortization",
                "DepreciationAndAmortization",
                "DepreciationAmortizationAndAccretionNet",
            ),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
        ),
        # FASB US-GAAP calc linkbase: IncreaseDecreaseIn* asset tags have crdr='C' (calc weight
        # -1 to CFO, so positive raw value = asset increase = positive WC accrual).
        "cf_delta_accounts_receivable": MetricSpec(
            name="cf_delta_accounts_receivable",
            tags=("IncreaseDecreaseInAccountsReceivable",),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
            expected_crdr="C",
        ),
        "cf_delta_inventories": MetricSpec(
            name="cf_delta_inventories",
            tags=("IncreaseDecreaseInInventories",),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
            expected_crdr="C",
        ),
        "cf_delta_prepaid_other_assets": MetricSpec(
            name="cf_delta_prepaid_other_assets",
            tags=(
                "IncreaseDecreaseInPrepaidDeferredExpenseAndOtherAssets",
                "IncreaseDecreaseInOtherOperatingAssets",
            ),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
            expected_crdr="C",
        ),
        # Liability change tags have crdr='D' (calc weight +1 to CFO, so positive raw value =
        # liability increase = cash inflow = negative WC accrual).
        "cf_delta_accounts_payable": MetricSpec(
            name="cf_delta_accounts_payable",
            tags=("IncreaseDecreaseInAccountsPayable",),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
            expected_crdr="D",
        ),
        "cf_delta_accrued_liabilities": MetricSpec(
            name="cf_delta_accrued_liabilities",
            tags=("IncreaseDecreaseInAccruedLiabilities",),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
            expected_crdr="D",
        ),
        "cf_delta_accounts_payable_and_accrued": MetricSpec(
            name="cf_delta_accounts_payable_and_accrued",
            tags=("IncreaseDecreaseInAccountsPayableAndAccruedLiabilities",),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
            expected_crdr="D",
        ),
        "cf_delta_deferred_revenue": MetricSpec(
            name="cf_delta_deferred_revenue",
            tags=(
                "IncreaseDecreaseInContractWithCustomerLiability",
                "IncreaseDecreaseInDeferredRevenue",
            ),
            uom="USD",
            iord="D",
            qtrs_allowed=_DURATION_QTRS,
            additive=True,
            expected_crdr="D",
        ),
        # ------------------------------------------------------------------ Balance sheet (instant)
        "assets": MetricSpec(
            name="assets",
            tags=("Assets",),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "cash_and_equivalents": MetricSpec(
            name="cash_and_equivalents",
            tags=(
                "CashAndCashEquivalentsAtCarryingValue",
                "Cash",
            ),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "short_term_investments": MetricSpec(
            name="short_term_investments",
            tags=(
                "ShortTermInvestments",
                "MarketableSecuritiesCurrent",
                "AvailableForSaleSecuritiesDebtSecuritiesCurrent",
            ),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "cash_and_short_term_investments": MetricSpec(
            name="cash_and_short_term_investments",
            tags=("CashCashEquivalentsAndShortTermInvestments",),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "long_term_debt_noncurrent": MetricSpec(
            name="long_term_debt_noncurrent",
            tags=(
                "LongTermDebtNoncurrent",
                "LongTermDebtAndCapitalLeaseObligations",
                "LongTermDebtAndFinanceLeaseObligationsNoncurrent",
            ),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "long_term_debt_current": MetricSpec(
            name="long_term_debt_current",
            tags=(
                "LongTermDebtCurrent",
                "LongTermDebtAndCapitalLeaseObligationsCurrent",
                "LongTermDebtAndFinanceLeaseObligationsCurrent",
            ),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "long_term_debt_total": MetricSpec(
            name="long_term_debt_total",
            tags=("LongTermDebt",),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "debt_current": MetricSpec(
            name="debt_current",
            tags=("DebtCurrent",),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "short_term_borrowings": MetricSpec(
            name="short_term_borrowings",
            tags=("ShortTermBorrowings", "CommercialPaper"),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        # Official singular FASB tag is InventoryNet (NOT InventoriesNet).
        "inventory_net": MetricSpec(
            name="inventory_net",
            tags=("InventoryNet",),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        # Point-in-time ending shares (instant). CommonStockSharesIssued is banned.
        "common_stock_shares_outstanding": MetricSpec(
            name="common_stock_shares_outstanding",
            tags=("CommonStockSharesOutstanding",),
            uom="shares",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "accounts_receivable_net": MetricSpec(
            name="accounts_receivable_net",
            tags=("AccountsReceivableNetCurrent",),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "accounts_payable": MetricSpec(
            name="accounts_payable",
            tags=("AccountsPayableCurrent",),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "accrued_liabilities": MetricSpec(
            name="accrued_liabilities",
            tags=("AccruedLiabilitiesCurrent",),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
        "deferred_revenue_current": MetricSpec(
            name="deferred_revenue_current",
            tags=(
                "ContractWithCustomerLiabilityCurrent",
                "DeferredRevenueCurrent",
            ),
            uom="USD",
            iord="I",
            qtrs_allowed=_INSTANT_QTRS,
            additive=False,
        ),
    }
)

VALUE_FIELDS: tuple[str, ...] = (
    "revenue",
    "cost_of_revenue",
    "gross_profit",
    "sga_expense",
    "rd_expense",
    "operating_income",
    "eps_diluted",
    "eps_basic",
    "weighted_avg_diluted_shares",
    "weighted_avg_basic_shares",
    "operating_cash_flow",
    "depreciation_amortization",
    "cf_delta_accounts_receivable",
    "cf_delta_inventories",
    "cf_delta_prepaid_other_assets",
    "cf_delta_accounts_payable",
    "cf_delta_accrued_liabilities",
    "cf_delta_accounts_payable_and_accrued",
    "cf_delta_deferred_revenue",
    "assets",
    "cash_and_equivalents",
    "short_term_investments",
    "cash_and_short_term_investments",
    "long_term_debt_noncurrent",
    "long_term_debt_current",
    "long_term_debt_total",
    "debt_current",
    "short_term_borrowings",
    "total_debt",
    "inventory_net",
    "common_stock_shares_outstanding",
    "accounts_receivable_net",
    "accounts_payable",
    "accrued_liabilities",
    "deferred_revenue_current",
)

ADDITIVE_FLOW_METRICS: frozenset[str] = frozenset(
    name for name, spec in METRIC_SPECS.items() if spec.additive and not name.startswith("_")
)

_TAG_TO_TARGETS: dict[str, list[tuple[MetricSpec, int]]] = defaultdict(list)
for _spec in METRIC_SPECS.values():
    for _priority, _tag_name in enumerate(_spec.tags):
        _TAG_TO_TARGETS[_tag_name].append((_spec, _priority))
ALL_KNOWN_TAGS: frozenset[str] = frozenset(_TAG_TO_TARGETS)

_CF_ASSET_DELTA_FIELDS = (
    "cf_delta_accounts_receivable",
    "cf_delta_inventories",
    "cf_delta_prepaid_other_assets",
)
_CF_LIAB_DELTA_FIELDS_SEPARATE = (
    "cf_delta_accounts_payable",
    "cf_delta_accrued_liabilities",
)
_CF_LIAB_DELTA_COMBINED = "cf_delta_accounts_payable_and_accrued"
_CF_DEFERRED_REV_FIELD = "cf_delta_deferred_revenue"
_ALL_CF_DELTA_FIELDS = (
    *_CF_ASSET_DELTA_FIELDS,
    *_CF_LIAB_DELTA_FIELDS_SEPARATE,
    _CF_LIAB_DELTA_COMBINED,
    _CF_DEFERRED_REV_FIELD,
)


@dataclass(frozen=True)
class FieldProvenance:
    """Exact filing and XBRL provenance for one extracted or derived metric value."""

    field_name: str
    tag: str
    adsh: str
    filed_date: date
    accepted_at: datetime
    uom: str
    crdr: str | None = None
    derived: bool = False
    component_adshs: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class _SubmissionMeta:
    adsh: str
    cik: str
    source_cik: str
    sic: int | None
    fye: str
    afs: str
    countryinc: str
    form: str
    period: date | None
    fy: int | None
    fp: str
    filed_date: date
    accepted_at: datetime
    prevrpt: bool
    nciks: int | None


@dataclass(frozen=True)
class _TagInfo:
    iord: str
    crdr: str


@dataclass(frozen=True)
class _CandidateFact:
    value: Decimal
    priority: int
    provenance: FieldProvenance


@dataclass(frozen=True)
class FilingPeriodRecord:
    """One point-in-time row keyed by ``(cik, fiscal_period, accepted_at)``."""

    cik: str
    source_cik: str
    fiscal_period: str
    ddate: date
    qtrs: int
    period_label: str
    accepted_at: datetime
    filed_date: date
    adsh: str
    form: str
    sic: int | None
    fye: str
    afs: str
    fiscal_year: int | None
    fiscal_period_focus: str
    prevrpt: bool
    is_financial_sic: bool
    # Income statement (duration)
    revenue: Decimal | None = None
    cost_of_revenue: Decimal | None = None
    gross_profit: Decimal | None = None
    sga_expense: Decimal | None = None
    rd_expense: Decimal | None = None
    operating_income: Decimal | None = None
    eps_diluted: Decimal | None = None
    eps_basic: Decimal | None = None
    weighted_avg_diluted_shares: Decimal | None = None
    weighted_avg_basic_shares: Decimal | None = None
    # Cash flow statement (duration)
    operating_cash_flow: Decimal | None = None
    depreciation_amortization: Decimal | None = None
    cf_delta_accounts_receivable: Decimal | None = None
    cf_delta_inventories: Decimal | None = None
    cf_delta_prepaid_other_assets: Decimal | None = None
    cf_delta_accounts_payable: Decimal | None = None
    cf_delta_accrued_liabilities: Decimal | None = None
    cf_delta_accounts_payable_and_accrued: Decimal | None = None
    cf_delta_deferred_revenue: Decimal | None = None
    # Balance sheet (instant)
    assets: Decimal | None = None
    cash_and_equivalents: Decimal | None = None
    short_term_investments: Decimal | None = None
    cash_and_short_term_investments: Decimal | None = None
    long_term_debt_noncurrent: Decimal | None = None
    long_term_debt_current: Decimal | None = None
    long_term_debt_total: Decimal | None = None
    debt_current: Decimal | None = None
    short_term_borrowings: Decimal | None = None
    total_debt: Decimal | None = None
    inventory_net: Decimal | None = None
    common_stock_shares_outstanding: Decimal | None = None
    accounts_receivable_net: Decimal | None = None
    accounts_payable: Decimal | None = None
    accrued_liabilities: Decimal | None = None
    deferred_revenue_current: Decimal | None = None
    # Basis, provenance, and explicit fail-closed flags
    eps_basis: str | None = None
    wtd_shares_basis: str | None = None
    is_derived_q4: bool = False
    is_derived_quarter: bool = False
    provenance: Mapping[str, FieldProvenance] = field(default_factory=lambda: MappingProxyType({}))
    reasons: tuple[str, ...] = ()

    @property
    def key(self) -> tuple[str, str, datetime]:
        """Primary point-in-time key: ``(cik, fiscal_period, accepted_at)``."""
        return (self.cik, self.fiscal_period, self.accepted_at)

    def get_value(self, field_name: str) -> Decimal | None:
        """Return the typed ``Decimal`` value for a canonical field name."""
        if field_name not in VALUE_FIELDS:
            raise SecEdgarError(f"unknown canonical field: {field_name}")
        value: Decimal | None = getattr(self, field_name)
        return value


@dataclass(frozen=True)
class SecEdgarParseResult:
    """Offline FSDS parse output with explicit rejection counts and warnings."""

    rows: tuple[FilingPeriodRecord, ...]
    rejections: Mapping[str, int]
    warnings: tuple[str, ...]
    source_zips: tuple[str, ...]

    def to_dataframe(self) -> pd.DataFrame:
        """Convert point-in-time records to a typed DataFrame with provenance columns."""
        records: list[dict[str, object]] = []
        for row in self.rows:
            entry: dict[str, object] = {
                "cik": row.cik,
                "fiscal_period": row.fiscal_period,
                "accepted_at": row.accepted_at,
                "source_cik": row.source_cik,
                "ddate": row.ddate,
                "qtrs": row.qtrs,
                "period_label": row.period_label,
                "filed_date": row.filed_date,
                "adsh": row.adsh,
                "form": row.form,
                "sic": row.sic,
                "fye": row.fye,
                "afs": row.afs,
                "fiscal_year": row.fiscal_year,
                "fiscal_period_focus": row.fiscal_period_focus,
                "prevrpt": row.prevrpt,
                "is_financial_sic": row.is_financial_sic,
                "eps_basis": row.eps_basis,
                "wtd_shares_basis": row.wtd_shares_basis,
                "is_derived_q4": row.is_derived_q4,
                "is_derived_quarter": row.is_derived_quarter,
            }
            for field_name in VALUE_FIELDS:
                val = row.get_value(field_name)
                entry[field_name] = float(val) if val is not None else math.nan
            for field_name in VALUE_FIELDS:
                prov = row.provenance.get(field_name)
                entry[f"tag_{field_name}"] = prov.tag if prov is not None else None
                entry[f"adsh_{field_name}"] = prov.adsh if prov is not None else None
            entry["reasons"] = ";".join(row.reasons)
            records.append(entry)

        columns = [
            "cik",
            "fiscal_period",
            "accepted_at",
            "source_cik",
            "ddate",
            "qtrs",
            "period_label",
            "filed_date",
            "adsh",
            "form",
            "sic",
            "fye",
            "afs",
            "fiscal_year",
            "fiscal_period_focus",
            "prevrpt",
            "is_financial_sic",
            "eps_basis",
            "wtd_shares_basis",
            "is_derived_q4",
            "is_derived_quarter",
            *VALUE_FIELDS,
            *(f"tag_{name}" for name in VALUE_FIELDS),
            *(f"adsh_{name}" for name in VALUE_FIELDS),
            "reasons",
        ]
        if not records:
            df = pd.DataFrame(columns=columns)
            df["accepted_at"] = pd.to_datetime(df["accepted_at"], utc=True)
            return df
        df = pd.DataFrame.from_records(records, columns=columns)
        df["accepted_at"] = pd.to_datetime(df["accepted_at"], utc=True)
        return df


@dataclass(frozen=True)
class TtmFundamentalSnapshot:
    """As-of point-in-time TTM fundamentals and ``factor_ranker_v2`` factor inputs."""

    cik: str
    source_cik: str
    as_of: datetime
    mode: Literal["first_filed", "latest_as_of"]
    latest_ddate: date | None
    latest_filed_date: date | None
    latest_accepted_at: datetime | None
    latest_adsh: str | None
    sic: int | None
    is_financial_sic: bool
    ttm_quarters: tuple[date, ...]
    ttm_adshs: tuple[str, ...]
    assets: Decimal | None
    ttm_revenue: Decimal | None
    ttm_gross_profit: Decimal | None
    ttm_sga_expense: Decimal | None
    ttm_rd_expense: Decimal | None
    ttm_operating_income: Decimal | None
    ttm_wc_accruals: Decimal | None
    cbop: Decimal | None
    op_a_fallback: Decimal | None
    quality_value: Decimal | None
    quality_basis: Literal["cbop", "op_a_fallback"] | None
    total_debt: Decimal | None
    cash_and_equivalents: Decimal | None
    cash_and_short_term_investments: Decimal | None
    ev_cash: Decimal | None
    shares_outstanding_raw: Decimal | None
    shares_outstanding_adjusted: Decimal | None
    shares_basis: str | None
    weighted_avg_diluted_shares: Decimal | None
    weighted_avg_basic_shares: Decimal | None
    eps_diluted: Decimal | None
    eps_diluted_adjusted: Decimal | None
    eps_basis: str | None
    eps_basic: Decimal | None
    inventory_net: Decimal | None
    stale: bool
    reasons: tuple[str, ...]
    provenance: Mapping[str, FieldProvenance]


# --------------------------------------------------------------------------- Validation helpers


def normalize_cik(raw: str) -> str:
    """Normalize a numeric CIK string to 10-digit zero-padded form, failing closed."""
    if not isinstance(raw, str):
        raise SecEdgarError(f"CIK must be a string, got {type(raw).__name__}")
    stripped = raw.strip()
    if not stripped or not stripped.isascii() or not stripped.isdigit():
        raise SecEdgarError(f"invalid CIK value: {raw!r}")
    if len(stripped) > 10:
        raise SecEdgarError(f"CIK exceeds 10 digits: {raw!r}")
    return stripped.zfill(10)


def normalize_cik_aliases(aliases: Mapping[str, str] | None) -> dict[str, str]:
    """Validate explicit legacy->successor CIK alias mapping (no self-loops or chains)."""
    if not aliases:
        return {}
    normalized: dict[str, str] = {}
    for legacy_raw, successor_raw in aliases.items():
        legacy = normalize_cik(legacy_raw)
        successor = normalize_cik(successor_raw)
        if legacy == successor:
            raise SecEdgarError(f"self-referential CIK alias: {legacy}")
        if legacy in normalized and normalized[legacy] != successor:
            raise SecEdgarError(f"conflicting CIK alias for {legacy}")
        normalized[legacy] = successor
    overlap = set(normalized) & set(normalized.values())
    if overlap:
        raise SecEdgarError(f"chained or cyclic CIK alias detected: {sorted(overlap)}")
    return normalized


def _parse_yyyymmdd(raw: str, *, context: str) -> date:
    text = raw.strip()
    if len(text) != 8 or not text.isascii() or not text.isdigit():
        raise SecEdgarError(f"invalid YYYYMMDD date for {context}: {raw!r}")
    try:
        return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    except ValueError as exc:
        raise SecEdgarError(f"invalid calendar date for {context}: {raw!r}") from exc


def _parse_accepted(raw: str, *, adsh: str) -> datetime:
    """Parse FSDS ``sub.accepted`` (19-char or trailing ``.0``) as Eastern -> UTC."""
    text = raw.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            naive = datetime.strptime(text, fmt)  # noqa: DTZ007
        except ValueError:
            continue
        return naive.replace(tzinfo=EASTERN_TZ).astimezone(UTC)
    raise SecEdgarError(f"invalid accepted timestamp for {adsh}: {raw!r}")


def _parse_optional_int(raw: str, *, context: str, lo: int, hi: int) -> int | None:
    text = raw.strip()
    if not text:
        return None
    if not (text.isascii() and (text.isdigit() or (text.startswith("-") and text[1:].isdigit()))):
        raise SecEdgarError(f"invalid integer for {context}: {raw!r}")
    value = int(text)
    if not (lo <= value <= hi):
        raise SecEdgarError(f"integer out of range [{lo}, {hi}] for {context}: {value}")
    return value


def _parse_bool01(raw: str, *, context: str) -> bool:
    text = raw.strip()
    if text == "0":
        return False
    if text == "1":
        return True
    raise SecEdgarError(f"expected '0' or '1' for {context}: {raw!r}")


def _parse_decimal(raw: str, *, context: str) -> Decimal | None:
    text = raw.strip()
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise SecEdgarError(f"invalid numeric value for {context}: {raw!r}") from exc
    if not value.is_finite():
        raise SecEdgarError(f"non-finite numeric value for {context}: {raw!r}")
    return value


def _require_aware_utc(value: datetime, *, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise SecEdgarError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(UTC)


def _months_diff(later: date, earlier: date) -> int:
    return (later.year - earlier.year) * 12 + (later.month - earlier.month)


def _ytd_tolerance(reference: Decimal) -> Decimal:
    return max(YTD_ABS_TOLERANCE_USD, YTD_REL_TOLERANCE * abs(reference))


def _gross_profit_tolerance(reported: Decimal) -> Decimal:
    return max(GROSS_PROFIT_ABS_TOLERANCE_USD, GROSS_PROFIT_REL_TOLERANCE * abs(reported))


def _is_financial_sic(sic: int | None) -> bool:
    return sic is not None and 6000 <= sic <= 6999


# --------------------------------------------------------------------------- ZIP/TSV readers


def _open_zip_tsv(
    zf: zipfile.ZipFile,
    member_name: str,
    required_columns: Sequence[str],
) -> tuple[dict[str, int], io.TextIOWrapper, int]:
    """Open a required/validated TSV member directly from a ZipFile without extraction."""
    try:
        stream = zf.open(member_name, "r")
    except KeyError as exc:
        raise SecEdgarError(f"missing required archive member: {member_name}") from exc
    wrapper = io.TextIOWrapper(stream, encoding="utf-8", errors="strict", newline="")
    header_line = wrapper.readline()
    if not header_line:
        wrapper.close()
        raise SecEdgarError(f"empty TSV file in archive: {member_name}")
    if "\x00" in header_line:
        wrapper.close()
        raise SecEdgarError(f"NUL byte in TSV header: {member_name}")
    headers = [col.strip() for col in header_line.rstrip("\r\n").split("\t")]
    if len(headers) != len(set(headers)):
        wrapper.close()
        raise SecEdgarError(f"duplicate column header in {member_name}: {headers}")
    col_idx = {name: idx for idx, name in enumerate(headers)}
    missing = [col for col in required_columns if col not in col_idx]
    if missing:
        wrapper.close()
        raise SecEdgarError(f"{member_name} missing required columns: {missing}")
    return col_idx, wrapper, len(headers)


def _iter_tsv_rows(
    wrapper: io.TextIOWrapper,
    *,
    member_name: str,
    expected_width: int,
) -> Iterable[list[str]]:
    for line_no, raw_line in enumerate(wrapper, start=2):
        if "\x00" in raw_line:
            raise SecEdgarError(f"NUL byte in {member_name} row {line_no}")
        stripped = raw_line.rstrip("\r\n")
        if not stripped:
            continue
        fields = stripped.split("\t")
        if len(fields) != expected_width:
            raise SecEdgarError(
                f"{member_name} row {line_no}: expected {expected_width} columns, got {len(fields)}"
            )
        yield fields


def _validate_archive_members(zf: zipfile.ZipFile, *, zip_path: Path) -> set[str]:
    names = zf.namelist()
    counts = Counter(names)
    duplicates = sorted(name for name, count in counts.items() if count > 1)
    if duplicates:
        raise SecEdgarError(f"{zip_path.name}: duplicate archive members: {duplicates}")
    for name in names:
        if name.startswith("/") or ".." in Path(name).parts:
            raise SecEdgarError(f"{zip_path.name}: unsafe archive member path: {name!r}")
    present = set(names)
    missing = [m for m in REQUIRED_ZIP_MEMBERS if m not in present]
    if missing:
        raise SecEdgarError(f"{zip_path.name}: missing required FSDS files: {missing}")
    return present


def _read_submissions(
    zf: zipfile.ZipFile,
    *,
    cik_filter: AbstractSet[str] | None,
    cik_aliases: Mapping[str, str],
    rejections: Counter[str],
) -> tuple[dict[str, _SubmissionMeta], dict[str, _SubmissionMeta]]:
    col, wrapper, width = _open_zip_tsv(zf, "sub.txt", REQUIRED_SUB_COLUMNS)
    kept: dict[str, _SubmissionMeta] = {}
    all_seen: dict[str, _SubmissionMeta] = {}
    try:
        for row in _iter_tsv_rows(wrapper, member_name="sub.txt", expected_width=width):
            adsh = row[col["adsh"]].strip()
            if not adsh:
                raise SecEdgarError("sub.txt contains empty adsh")
            if adsh in all_seen:
                raise SecEdgarError(f"sub.txt contains duplicate adsh: {adsh}")
            source_cik = normalize_cik(row[col["cik"]])
            cik = cik_aliases.get(source_cik, source_cik)
            sic = _parse_optional_int(row[col["sic"]], context=f"sub.sic:{adsh}", lo=0, hi=9999)
            form = row[col["form"]].strip()
            period_raw = row[col["period"]].strip()
            period = (
                _parse_yyyymmdd(period_raw, context=f"sub.period:{adsh}") if period_raw else None
            )
            fy = _parse_optional_int(row[col["fy"]], context=f"sub.fy:{adsh}", lo=1900, hi=2200)
            filed_date = _parse_yyyymmdd(row[col["filed"]], context=f"sub.filed:{adsh}")
            accepted_at = _parse_accepted(row[col["accepted"]], adsh=adsh)
            prevrpt = _parse_bool01(row[col["prevrpt"]], context=f"sub.prevrpt:{adsh}")
            nciks_idx = col.get("nciks")
            nciks = (
                _parse_optional_int(row[nciks_idx], context=f"sub.nciks:{adsh}", lo=1, hi=1000)
                if nciks_idx is not None
                else None
            )
            afs = row[col["afs"]].strip() if "afs" in col else ""
            countryinc = row[col["countryinc"]].strip() if "countryinc" in col else ""
            meta = _SubmissionMeta(
                adsh=adsh,
                cik=cik,
                source_cik=source_cik,
                sic=sic,
                fye=row[col["fye"]].strip(),
                afs=afs,
                countryinc=countryinc,
                form=form,
                period=period,
                fy=fy,
                fp=row[col["fp"]].strip(),
                filed_date=filed_date,
                accepted_at=accepted_at,
                prevrpt=prevrpt,
                nciks=nciks,
            )
            all_seen[adsh] = meta
            if form not in ALLOWED_FORMS:
                rejections["excluded_form"] += 1
                continue
            if cik_filter is not None and cik not in cik_filter:
                rejections["excluded_cik_filter"] += 1
                continue
            kept[adsh] = meta
    except UnicodeDecodeError as exc:
        raise SecEdgarError(f"invalid UTF-8 in sub.txt: {exc}") from exc
    finally:
        wrapper.close()
    return kept, all_seen


def _read_tags(zf: zipfile.ZipFile) -> dict[tuple[str, str], _TagInfo]:
    col, wrapper, width = _open_zip_tsv(zf, "tag.txt", REQUIRED_TAG_COLUMNS)
    tag_map: dict[tuple[str, str], _TagInfo] = {}
    seen_pks: set[tuple[str, str]] = set()
    crdr_idx = col.get("crdr")
    try:
        for row in _iter_tsv_rows(wrapper, member_name="tag.txt", expected_width=width):
            tag = row[col["tag"]].strip()
            version = row[col["version"]].strip()
            if not tag or not version:
                raise SecEdgarError("tag.txt contains empty tag or version")
            pk = (tag, version)
            if pk in seen_pks:
                raise SecEdgarError(f"tag.txt contains duplicate key: {pk}")
            seen_pks.add(pk)
            custom = _parse_bool01(row[col["custom"]], context=f"tag.custom:{tag}")
            iord = row[col["iord"]].strip()
            if iord not in {"I", "D", ""}:
                raise SecEdgarError(f"invalid tag.iord for {tag}: {iord!r}")
            crdr = row[crdr_idx].strip() if crdr_idx is not None else ""
            if crdr not in {"C", "D", ""}:
                raise SecEdgarError(f"invalid tag.crdr for {tag}: {crdr!r}")
            if custom or not version.startswith("us-gaap/") or tag not in ALL_KNOWN_TAGS:
                continue
            tag_map[pk] = _TagInfo(iord=iord, crdr=crdr)
    except UnicodeDecodeError as exc:
        raise SecEdgarError(f"invalid UTF-8 in tag.txt: {exc}") from exc
    finally:
        wrapper.close()
    return tag_map


def _read_pre_allowed(
    zf: zipfile.ZipFile,
    *,
    kept_adshs: AbstractSet[str],
) -> set[tuple[str, str, str]]:
    col, wrapper, width = _open_zip_tsv(zf, OPTIONAL_PRE_MEMBER, REQUIRED_PRE_COLUMNS)
    allowed: set[tuple[str, str, str]] = set()
    try:
        for row in _iter_tsv_rows(wrapper, member_name=OPTIONAL_PRE_MEMBER, expected_width=width):
            adsh = row[col["adsh"]].strip()
            if adsh not in kept_adshs:
                continue
            tag = row[col["tag"]].strip()
            version = row[col["version"]].strip()
            if tag not in ALL_KNOWN_TAGS or not version.startswith("us-gaap/"):
                continue
            stmt = row[col["stmt"]].strip()
            inpth = row[col["inpth"]].strip()
            if stmt not in PRIMARY_STATEMENTS:
                continue
            # Ending shares are frequently reported parenthetically (inpth=1) on BS.
            if inpth == "0" or tag == "CommonStockSharesOutstanding":
                allowed.add((adsh, tag, version))
    except UnicodeDecodeError as exc:
        raise SecEdgarError(f"invalid UTF-8 in {OPTIONAL_PRE_MEMBER}: {exc}") from exc
    finally:
        wrapper.close()
    return allowed


def _classify_num_row(
    *,
    adsh: str,
    tag: str,
    version: str,
    ddate: date,
    qtrs: int,
    uom: str,
    value: Decimal,
    meta: _SubmissionMeta,
    tag_info: _TagInfo,
    rejections: Counter[str],
    candidates: dict[tuple[str, date, int], dict[str, _CandidateFact]],
) -> None:
    targets = _TAG_TO_TARGETS[tag]
    period_key = (adsh, ddate, qtrs)
    bucket = candidates.setdefault(period_key, {})

    for spec, priority in targets:
        if uom != spec.uom:
            rejections["excluded_uom_mismatch"] += 1
            continue
        if qtrs not in spec.qtrs_allowed:
            rejections["excluded_qtrs_mismatch"] += 1
            continue
        if tag_info.iord and tag_info.iord != spec.iord:
            rejections["excluded_iord_mismatch"] += 1
            continue
        if spec.expected_crdr and tag_info.crdr and tag_info.crdr != spec.expected_crdr:
            rejections["unexpected_crdr"] += 1
            continue
        if spec.name == "assets" and value <= 0:
            rejections["non_positive_assets"] += 1
            continue
        prov = FieldProvenance(
            field_name=spec.name,
            tag=tag,
            adsh=adsh,
            filed_date=meta.filed_date,
            accepted_at=meta.accepted_at,
            uom=uom,
            crdr=tag_info.crdr or None,
        )
        existing = bucket.get(spec.name)
        if existing is None or priority < existing.priority:
            bucket[spec.name] = _CandidateFact(value=value, priority=priority, provenance=prov)
        elif priority == existing.priority and value != existing.value:
            raise SecEdgarError(
                f"conflicting values for ({adsh}, {tag}, {ddate}, qtrs={qtrs}): "
                f"{existing.value} vs {value}"
            )


def _record_from_values(
    values: Mapping[str, Decimal | None],
    **meta: object,
) -> FilingPeriodRecord:
    """Build ``FilingPeriodRecord`` with explicit typed keyword arguments for strict mypy."""
    return FilingPeriodRecord(
        cik=meta["cik"],  # type: ignore[arg-type]
        source_cik=meta["source_cik"],  # type: ignore[arg-type]
        fiscal_period=meta["fiscal_period"],  # type: ignore[arg-type]
        ddate=meta["ddate"],  # type: ignore[arg-type]
        qtrs=meta["qtrs"],  # type: ignore[arg-type]
        period_label=meta["period_label"],  # type: ignore[arg-type]
        accepted_at=meta["accepted_at"],  # type: ignore[arg-type]
        filed_date=meta["filed_date"],  # type: ignore[arg-type]
        adsh=meta["adsh"],  # type: ignore[arg-type]
        form=meta["form"],  # type: ignore[arg-type]
        sic=meta["sic"],  # type: ignore[arg-type]
        fye=meta["fye"],  # type: ignore[arg-type]
        afs=meta["afs"],  # type: ignore[arg-type]
        fiscal_year=meta["fiscal_year"],  # type: ignore[arg-type]
        fiscal_period_focus=meta["fiscal_period_focus"],  # type: ignore[arg-type]
        prevrpt=meta["prevrpt"],  # type: ignore[arg-type]
        is_financial_sic=meta["is_financial_sic"],  # type: ignore[arg-type]
        eps_basis=meta.get("eps_basis"),  # type: ignore[arg-type]
        wtd_shares_basis=meta.get("wtd_shares_basis"),  # type: ignore[arg-type]
        is_derived_q4=bool(meta.get("is_derived_q4", False)),
        is_derived_quarter=bool(meta.get("is_derived_quarter", False)),
        provenance=meta["provenance"],  # type: ignore[arg-type]
        reasons=meta["reasons"],  # type: ignore[arg-type]
        revenue=values.get("revenue"),
        cost_of_revenue=values.get("cost_of_revenue"),
        gross_profit=values.get("gross_profit"),
        sga_expense=values.get("sga_expense"),
        rd_expense=values.get("rd_expense"),
        operating_income=values.get("operating_income"),
        eps_diluted=values.get("eps_diluted"),
        eps_basic=values.get("eps_basic"),
        weighted_avg_diluted_shares=values.get("weighted_avg_diluted_shares"),
        weighted_avg_basic_shares=values.get("weighted_avg_basic_shares"),
        operating_cash_flow=values.get("operating_cash_flow"),
        depreciation_amortization=values.get("depreciation_amortization"),
        cf_delta_accounts_receivable=values.get("cf_delta_accounts_receivable"),
        cf_delta_inventories=values.get("cf_delta_inventories"),
        cf_delta_prepaid_other_assets=values.get("cf_delta_prepaid_other_assets"),
        cf_delta_accounts_payable=values.get("cf_delta_accounts_payable"),
        cf_delta_accrued_liabilities=values.get("cf_delta_accrued_liabilities"),
        cf_delta_accounts_payable_and_accrued=values.get("cf_delta_accounts_payable_and_accrued"),
        cf_delta_deferred_revenue=values.get("cf_delta_deferred_revenue"),
        assets=values.get("assets"),
        cash_and_equivalents=values.get("cash_and_equivalents"),
        short_term_investments=values.get("short_term_investments"),
        cash_and_short_term_investments=values.get("cash_and_short_term_investments"),
        long_term_debt_noncurrent=values.get("long_term_debt_noncurrent"),
        long_term_debt_current=values.get("long_term_debt_current"),
        long_term_debt_total=values.get("long_term_debt_total"),
        debt_current=values.get("debt_current"),
        short_term_borrowings=values.get("short_term_borrowings"),
        total_debt=values.get("total_debt"),
        inventory_net=values.get("inventory_net"),
        common_stock_shares_outstanding=values.get("common_stock_shares_outstanding"),
        accounts_receivable_net=values.get("accounts_receivable_net"),
        accounts_payable=values.get("accounts_payable"),
        accrued_liabilities=values.get("accrued_liabilities"),
        deferred_revenue_current=values.get("deferred_revenue_current"),
    )


def _filter_num_row(
    row: Sequence[str],
    col: Mapping[str, int],
    *,
    tag_map: Mapping[tuple[str, str], _TagInfo],
    rejections: Counter[str],
) -> tuple[str, str, str, _TagInfo] | None:
    """Apply fast consolidated/taxonomy/decoy/UOM filters before PK and numeric parsing."""
    tag = row[col["tag"]].strip()
    version = row[col["version"]].strip()
    uom = row[col["uom"]].strip()
    tag_info = tag_map.get((tag, version))
    reason: str | None = None
    if row[col["segments"]].strip():
        reason = "excluded_segmented"
    elif row[col["coreg"]].strip():
        reason = "excluded_coreg"
    elif tag in BANNED_DECOY_TAGS:
        reason = "banned_decoy_tag"
    elif not version.startswith("us-gaap/"):
        reason = "excluded_taxonomy"
    elif tag not in ALL_KNOWN_TAGS:
        reason = "unmapped_tag"
    elif tag_info is None:
        reason = "custom_or_unknown_tag"
    elif uom not in ALLOWED_UOMS:
        reason = "excluded_uom"
    if reason is not None or tag_info is None:
        rejections[reason or "custom_or_unknown_tag"] += 1
        return None
    return tag, version, uom, tag_info


def _read_num_candidates(
    zf: zipfile.ZipFile,
    *,
    submissions: Mapping[str, _SubmissionMeta],
    tag_map: Mapping[tuple[str, str], _TagInfo],
    pre_allowed: AbstractSet[tuple[str, str, str]] | None,
    rejections: Counter[str],
) -> dict[tuple[str, date, int], dict[str, _CandidateFact]]:
    col, wrapper, width = _open_zip_tsv(zf, "num.txt", REQUIRED_NUM_COLUMNS)
    candidates: dict[tuple[str, date, int], dict[str, _CandidateFact]] = {}
    seen_pks: set[tuple[str, str, str, date, int, str]] = set()
    try:
        for line_no, row in enumerate(
            _iter_tsv_rows(wrapper, member_name="num.txt", expected_width=width),
            start=2,
        ):
            adsh = row[col["adsh"]].strip()
            meta = submissions.get(adsh)
            if meta is None:
                continue
            filtered = _filter_num_row(row, col, tag_map=tag_map, rejections=rejections)
            if filtered is None:
                continue
            tag, version, uom, tag_info = filtered
            qtrs = _parse_optional_int(
                row[col["qtrs"]], context=f"num.qtrs row {line_no}", lo=-1000, hi=1000
            )
            if qtrs is None:
                raise SecEdgarError(f"num.txt row {line_no}: empty qtrs")
            if qtrs not in ALLOWED_QTRS:
                rejections["excluded_qtrs"] += 1
                continue
            ddate = _parse_yyyymmdd(row[col["ddate"]], context=f"num.ddate row {line_no}")
            pk = (adsh, tag, version, ddate, qtrs, uom)
            if pk in seen_pks:
                raise SecEdgarError(f"num.txt row {line_no}: duplicate primary key {pk}")
            seen_pks.add(pk)
            value = _parse_decimal(row[col["value"]], context=f"num.value row {line_no}")
            if value is None:
                rejections["null_value"] += 1
                continue
            if pre_allowed is not None and (adsh, tag, version) not in pre_allowed:
                rejections["excluded_non_primary_stmt"] += 1
                continue
            _classify_num_row(
                adsh=adsh,
                tag=tag,
                version=version,
                ddate=ddate,
                qtrs=qtrs,
                uom=uom,
                value=value,
                meta=meta,
                tag_info=tag_info,
                rejections=rejections,
                candidates=candidates,
            )
    except UnicodeDecodeError as exc:
        raise SecEdgarError(f"invalid UTF-8 in num.txt: {exc}") from exc
    finally:
        wrapper.close()
    return candidates


# --------------------------------------------------------------------------- Record construction


def _derive_gross_profit(
    values: dict[str, Decimal | None],
    prov: dict[str, FieldProvenance],
    *,
    reasons: list[str],
    meta: _SubmissionMeta,
    is_fin: bool,
    qtrs: int,
) -> None:
    if qtrs == 0:
        return
    if is_fin:
        values["gross_profit"] = None
        prov.pop("gross_profit", None)
        reasons.append("NO_GROSS_PROFIT_FINANCIAL")
        return
    rev = values.get("revenue")
    cogs = values.get("cost_of_revenue")
    reported_gp = values.get("gross_profit")
    if rev is not None and cogs is not None:
        derived_gp = rev - cogs
        if reported_gp is None:
            values["gross_profit"] = derived_gp
            rev_p = prov["revenue"]
            cogs_p = prov["cost_of_revenue"]
            prov["gross_profit"] = FieldProvenance(
                field_name="gross_profit",
                tag=f"DERIVED:{rev_p.tag}-{cogs_p.tag}",
                adsh=meta.adsh,
                filed_date=meta.filed_date,
                accepted_at=meta.accepted_at,
                uom="USD",
                derived=True,
                component_adshs=(meta.adsh,),
                reasons=("DERIVED_GROSS_PROFIT",),
            )
            reasons.append("DERIVED_GROSS_PROFIT")
        elif abs(derived_gp - reported_gp) > _gross_profit_tolerance(reported_gp):
            reasons.append("GROSS_PROFIT_MISMATCH")


def _derive_sga_and_balance_helpers(
    bucket: Mapping[str, _CandidateFact],
    values: dict[str, Decimal | None],
    *,
    prov: dict[str, FieldProvenance],
    reasons: list[str],
    meta: _SubmissionMeta,
    qtrs: int,
) -> None:
    if qtrs != 0:
        if (
            values.get("sga_expense") is None
            and "_sga_selling_marketing" in bucket
            and "_sga_general_admin" in bucket
        ):
            sm = bucket["_sga_selling_marketing"]
            ga = bucket["_sga_general_admin"]
            values["sga_expense"] = sm.value + ga.value
            prov["sga_expense"] = FieldProvenance(
                field_name="sga_expense",
                tag=f"DERIVED:{sm.provenance.tag}+{ga.provenance.tag}",
                adsh=meta.adsh,
                filed_date=meta.filed_date,
                accepted_at=meta.accepted_at,
                uom="USD",
                derived=True,
                component_adshs=(meta.adsh,),
                reasons=("DERIVED_SGA",),
            )
            reasons.append("DERIVED_SGA")
        if values.get("rd_expense") is None:
            reasons.append("NO_RD_REPORTED")
        return

    # Instant balance-sheet helpers: cash+STI and total debt (never silently coerce missing to 0).
    cash = values.get("cash_and_equivalents")
    sti = values.get("short_term_investments")
    if values.get("cash_and_short_term_investments") is None and cash is not None:
        if sti is not None:
            values["cash_and_short_term_investments"] = cash + sti
            prov["cash_and_short_term_investments"] = FieldProvenance(
                field_name="cash_and_short_term_investments",
                tag=f"DERIVED:{prov['cash_and_equivalents'].tag}+{prov['short_term_investments'].tag}",
                adsh=meta.adsh,
                filed_date=meta.filed_date,
                accepted_at=meta.accepted_at,
                uom="USD",
                derived=True,
                component_adshs=(meta.adsh,),
            )
        else:
            reasons.append("NO_SHORT_TERM_INVESTMENTS")

    _derive_total_debt(values, prov, reasons, meta)

    if values.get("inventory_net") is None:
        reasons.append("NO_INVENTORY_REPORTED")
    if values.get("common_stock_shares_outstanding") is None:
        reasons.append("NO_PIT_SHARES_IN_FSDS")


def _sum_debt_components(
    keys: Sequence[str],
    values: Mapping[str, Decimal | None],
    prov: Mapping[str, FieldProvenance],
) -> tuple[Decimal, str]:
    present = [key for key in keys if values.get(key) is not None]
    total = sum((values[k] or Decimal(0) for k in present), Decimal(0))
    tags = [prov[k].tag for k in present]
    tag = f"DERIVED:{'+'.join(tags)}" if len(tags) > 1 else tags[0]
    return total, tag


def _derive_total_debt(
    values: dict[str, Decimal | None],
    prov: dict[str, FieldProvenance],
    reasons: list[str],
    meta: _SubmissionMeta,
) -> None:
    lt_nc = values.get("long_term_debt_noncurrent")
    lt_cur = values.get("long_term_debt_current")
    lt_tot = values.get("long_term_debt_total")
    debt_cur = values.get("debt_current")
    st_borr = values.get("short_term_borrowings")
    debt_reasons: tuple[str, ...] = ()

    if debt_cur is not None and lt_nc is not None:
        total, tag = _sum_debt_components(
            ("debt_current", "long_term_debt_noncurrent"), values, prov
        )
    elif lt_nc is not None:
        total, tag = _sum_debt_components(
            ("long_term_debt_noncurrent", "long_term_debt_current", "short_term_borrowings"),
            values,
            prov,
        )
        if lt_cur is None and st_borr is None:
            debt_reasons = ("MISSING_CURRENT_DEBT_LINE",)
            reasons.append("MISSING_CURRENT_DEBT_LINE")
    elif lt_tot is not None:
        total, tag = _sum_debt_components(
            ("long_term_debt_total", "short_term_borrowings"), values, prov
        )
        if st_borr is None:
            debt_reasons = ("MISSING_SHORT_TERM_BORROWINGS",)
            reasons.append("MISSING_SHORT_TERM_BORROWINGS")
    elif debt_cur is not None or st_borr is not None or lt_cur is not None:
        keys = (
            ("debt_current",)
            if debt_cur is not None
            else ("short_term_borrowings", "long_term_debt_current")
        )
        total, tag = _sum_debt_components(keys, values, prov)
        debt_reasons = ("NO_LONG_TERM_DEBT",)
        reasons.append("NO_LONG_TERM_DEBT")
    else:
        reasons.append("NO_DEBT_REPORTED")
        return

    values["total_debt"] = total
    prov["total_debt"] = FieldProvenance(
        field_name="total_debt",
        tag=tag,
        adsh=meta.adsh,
        filed_date=meta.filed_date,
        accepted_at=meta.accepted_at,
        uom="USD",
        derived=tag.startswith("DERIVED:"),
        component_adshs=(meta.adsh,),
        reasons=debt_reasons,
    )


_QTRS_LABELS: Mapping[int, str] = MappingProxyType(
    {0: "INSTANT", 2: "Q2_YTD", 3: "Q3_YTD", 4: "FY"}
)


def _period_label(qtrs: int, *, fp: str, is_derived_q4: bool = False) -> str:
    mapped = _QTRS_LABELS.get(qtrs)
    if mapped is not None:
        return mapped
    if is_derived_q4 or fp == "FY":
        return "Q4"
    return fp if fp in {"Q1", "Q2", "Q3", "Q4"} else "Q_1"


def _basis_from_tag(prov: Mapping[str, FieldProvenance], field_name: str, kind: str) -> str | None:
    item = prov.get(field_name)
    if item is None:
        return None
    if kind == "eps":
        return "basic_and_diluted" if item.tag == "EarningsPerShareBasicAndDiluted" else "diluted"
    return (
        "basic_and_diluted"
        if item.tag == "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"
        else "diluted"
    )


def _build_record(
    meta: _SubmissionMeta,
    ddate: date,
    qtrs: int,
    bucket: Mapping[str, _CandidateFact],
) -> FilingPeriodRecord | None:
    values: dict[str, Decimal | None] = dict.fromkeys(VALUE_FIELDS)
    prov: dict[str, FieldProvenance] = {}
    for name in VALUE_FIELDS:
        cand = bucket.get(name)
        if cand is not None:
            values[name] = cand.value
            prov[name] = cand.provenance

    if not prov and "_sga_selling_marketing" not in bucket and "_sga_general_admin" not in bucket:
        return None

    reasons: list[str] = []
    is_fin = _is_financial_sic(meta.sic)
    _derive_gross_profit(values, prov, reasons=reasons, meta=meta, is_fin=is_fin, qtrs=qtrs)
    _derive_sga_and_balance_helpers(
        bucket, values, prov=prov, reasons=reasons, meta=meta, qtrs=qtrs
    )

    if not prov:
        return None

    return _record_from_values(
        values,
        cik=meta.cik,
        source_cik=meta.source_cik,
        fiscal_period=f"{ddate.isoformat()}:qtrs{qtrs}",
        ddate=ddate,
        qtrs=qtrs,
        period_label=_period_label(qtrs, fp=meta.fp),
        accepted_at=meta.accepted_at,
        filed_date=meta.filed_date,
        adsh=meta.adsh,
        form=meta.form,
        sic=meta.sic,
        fye=meta.fye,
        afs=meta.afs,
        fiscal_year=meta.fy,
        fiscal_period_focus=meta.fp,
        prevrpt=meta.prevrpt,
        is_financial_sic=is_fin,
        eps_basis=_basis_from_tag(prov, "eps_diluted", "eps"),
        wtd_shares_basis=_basis_from_tag(prov, "weighted_avg_diluted_shares", "shares"),
        provenance=MappingProxyType(prov),
        reasons=tuple(dict.fromkeys(reasons)),
    )


# --------------------------------------------------------------------------- Quarter derivation


def _pick_prior_field(
    by_cik_qtrs: Mapping[tuple[str, int], list[FilingPeriodRecord]],
    *,
    cik: str,
    target_ddate: date,
    months_back: int,
    qtrs: int,
    cutoff_accepted_at: datetime,
    field_name: str,
) -> tuple[Decimal, FieldProvenance] | None:
    candidates: list[tuple[FilingPeriodRecord, Decimal, FieldProvenance]] = []
    for rec in by_cik_qtrs.get((cik, qtrs), ()):
        if _months_diff(target_ddate, rec.ddate) != months_back:
            continue
        if rec.accepted_at > cutoff_accepted_at:
            continue
        val = rec.get_value(field_name)
        prov = rec.provenance.get(field_name)
        if val is not None and prov is not None:
            candidates.append((rec, val, prov))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0].filed_date, item[0].accepted_at, item[0].adsh))
    _, val, prov = candidates[0]
    return val, prov


def _check_ytd_reconciliation(
    rec: FilingPeriodRecord,
    by_cik_qtrs: Mapping[tuple[str, int], list[FilingPeriodRecord]],
    field_name: str,
    extra_reasons: list[str],
) -> None:
    ytd_val = rec.get_value(field_name)
    if ytd_val is None:
        return
    if rec.qtrs == 2:
        parts = [
            _pick_prior_field(
                by_cik_qtrs,
                cik=rec.cik,
                target_ddate=rec.ddate,
                months_back=offset,
                qtrs=1,
                cutoff_accepted_at=rec.accepted_at,
                field_name=field_name,
            )
            for offset in (3, 0)
        ]
    else:
        prior_ytd = _pick_prior_field(
            by_cik_qtrs,
            cik=rec.cik,
            target_ddate=rec.ddate,
            months_back=3,
            qtrs=rec.qtrs - 1,
            cutoff_accepted_at=rec.accepted_at,
            field_name=field_name,
        )
        curr_q = _pick_prior_field(
            by_cik_qtrs,
            cik=rec.cik,
            target_ddate=rec.ddate,
            months_back=0,
            qtrs=1,
            cutoff_accepted_at=rec.accepted_at,
            field_name=field_name,
        )
        parts = [prior_ytd, curr_q]
    if any(p is None for p in parts):
        return
    diff = sum((p[0] for p in parts if p is not None), Decimal(0)) - ytd_val
    if diff == 0:
        return
    if abs(diff) <= Decimal("1000000"):
        extra_reasons.append("ROUNDING_DIFF_WITHIN_1M")
    elif abs(diff) <= _ytd_tolerance(ytd_val):
        extra_reasons.append("ROUNDING_DIFF_WITHIN_TOL")
    else:
        extra_reasons.append("YTD_RECONCILIATION_MISMATCH")


def _reconcile_ytd_rows(
    records: list[FilingPeriodRecord],
    by_cik_qtrs: Mapping[tuple[str, int], list[FilingPeriodRecord]],
) -> list[FilingPeriodRecord]:
    """Check YTD/FY sums against standalone quarters within rounding tolerance."""
    updated: list[FilingPeriodRecord] = []
    for rec in records:
        if rec.qtrs not in {2, 3, 4}:
            updated.append(rec)
            continue
        extra_reasons: list[str] = list(rec.reasons)
        for field_name in ("revenue", "cost_of_revenue", "gross_profit"):
            _check_ytd_reconciliation(rec, by_cik_qtrs, field_name, extra_reasons)
        if len(extra_reasons) != len(rec.reasons):
            updated.append(_replace_record_reasons(rec, tuple(dict.fromkeys(extra_reasons))))
        else:
            updated.append(rec)
    return updated


def _replace_record_reasons(
    rec: FilingPeriodRecord,
    reasons: tuple[str, ...],
) -> FilingPeriodRecord:
    values = {name: rec.get_value(name) for name in VALUE_FIELDS}
    return _record_from_values(
        values,
        cik=rec.cik,
        source_cik=rec.source_cik,
        fiscal_period=rec.fiscal_period,
        ddate=rec.ddate,
        qtrs=rec.qtrs,
        period_label=rec.period_label,
        accepted_at=rec.accepted_at,
        filed_date=rec.filed_date,
        adsh=rec.adsh,
        form=rec.form,
        sic=rec.sic,
        fye=rec.fye,
        afs=rec.afs,
        fiscal_year=rec.fiscal_year,
        fiscal_period_focus=rec.fiscal_period_focus,
        prevrpt=rec.prevrpt,
        is_financial_sic=rec.is_financial_sic,
        eps_basis=rec.eps_basis,
        wtd_shares_basis=rec.wtd_shares_basis,
        is_derived_q4=rec.is_derived_q4,
        is_derived_quarter=rec.is_derived_quarter,
        provenance=rec.provenance,
        reasons=reasons,
    )


def _subtract_prior_or_components(
    base: FilingPeriodRecord,
    *,
    field_name: str,
    base_val: Decimal,
    by_cik_qtrs: Mapping[tuple[str, int], list[FilingPeriodRecord]],
) -> tuple[Decimal, list[FieldProvenance]] | None:
    """Compute ``base - prior_ytd`` or fallback to ``base - sum(standalone Qs)``."""
    prior = _pick_prior_field(
        by_cik_qtrs,
        cik=base.cik,
        target_ddate=base.ddate,
        months_back=3,
        qtrs=base.qtrs - 1,
        cutoff_accepted_at=base.accepted_at,
        field_name=field_name,
    )
    if prior is not None:
        return base_val - prior[0], [prior[1]]
    if base.qtrs not in {3, 4}:
        return None
    offsets = (9, 6, 3) if base.qtrs == 4 else (6, 3)
    parts = [
        _pick_prior_field(
            by_cik_qtrs,
            cik=base.cik,
            target_ddate=base.ddate,
            months_back=offset,
            qtrs=1,
            cutoff_accepted_at=base.accepted_at,
            field_name=field_name,
        )
        for offset in offsets
    ]
    if any(p is None for p in parts):
        return None
    nonnull = [p for p in parts if p is not None]
    return base_val - sum((p[0] for p in nonnull), Decimal(0)), [p[1] for p in nonnull]


def _derive_single_quarter(
    base: FilingPeriodRecord,
    *,
    by_cik_qtrs: Mapping[tuple[str, int], list[FilingPeriodRecord]],
    reported_by_cik_qtrs: Mapping[tuple[str, int], list[FilingPeriodRecord]],
    existing_standalone: Mapping[tuple[str, date, str], FilingPeriodRecord],
    rejections: Counter[str],
    warnings: list[str],
) -> FilingPeriodRecord | None:
    """Derive standalone Q2/Q3/Q4 additive flow metrics from YTD/FY minus first-filed prior."""
    is_q4 = base.qtrs == 4
    prefix = "DERIVED_Q4" if is_q4 else f"DERIVED_Q{base.qtrs}"
    values: dict[str, Decimal | None] = dict.fromkeys(VALUE_FIELDS)
    prov: dict[str, FieldProvenance] = {}
    reasons: list[str] = [prefix]
    max_accepted = base.accepted_at
    max_filed = base.filed_date
    standalone = existing_standalone.get((base.cik, base.ddate, base.adsh))

    # Never derive EPS or weighted-average shares by subtraction.
    for field_name in sorted(ADDITIVE_FLOW_METRICS):
        if base.is_financial_sic and field_name == "gross_profit":
            continue
        base_val = base.get_value(field_name)
        base_prov = base.provenance.get(field_name)
        if base_val is None or base_prov is None:
            continue
        if standalone is not None and standalone.get_value(field_name) is not None:
            continue
        computed = _subtract_prior_or_components(
            base, field_name=field_name, base_val=base_val, by_cik_qtrs=by_cik_qtrs
        )
        if computed is None:
            if is_q4 and field_name == "revenue":
                rejections["missing_q3_ytd_for_q4"] += 1
                reasons.append("MISSING_Q3_YTD_FOR_Q4")
            continue
        derived_val, comp_provs = computed
        prior_standalone = _pick_prior_field(
            reported_by_cik_qtrs,
            cik=base.cik,
            target_ddate=base.ddate,
            months_back=0,
            qtrs=1,
            cutoff_accepted_at=base.accepted_at,
            field_name=field_name,
        )
        if prior_standalone is not None:
            diff = prior_standalone[0] - derived_val
            if abs(diff) > _ytd_tolerance(base_val):
                warnings.append(
                    f"{base.cik} {base.ddate} {field_name}: standalone vs derived diff {diff}"
                )
                reasons.append("YTD_RECONCILIATION_MISMATCH")
            continue
        comp_max_acc = max((p.accepted_at for p in comp_provs), default=base.accepted_at)
        comp_max_filed = max((p.filed_date for p in comp_provs), default=base.filed_date)
        max_accepted = max(max_accepted, comp_max_acc)
        max_filed = max(max_filed, comp_max_filed)
        values[field_name] = derived_val
        comp_adshs = tuple(dict.fromkeys([base_prov.adsh, *(p.adsh for p in comp_provs)]))
        comp_tags = [base_prov.tag, *(p.tag for p in comp_provs)]
        prov[field_name] = FieldProvenance(
            field_name=field_name,
            tag=f"{prefix}({'-'.join(comp_tags)})",
            adsh=base.adsh,
            filed_date=max(base.filed_date, comp_max_filed),
            accepted_at=max(base.accepted_at, comp_max_acc),
            uom="USD",
            derived=True,
            component_adshs=comp_adshs,
            reasons=(prefix,),
        )

    if not prov:
        return None
    return _record_from_values(
        values,
        cik=base.cik,
        source_cik=base.source_cik,
        fiscal_period=f"{base.ddate.isoformat()}:qtrs1",
        ddate=base.ddate,
        qtrs=1,
        period_label="Q4" if is_q4 else f"Q{base.qtrs}",
        accepted_at=max_accepted,
        filed_date=max_filed,
        adsh=base.adsh,
        form=base.form,
        sic=base.sic,
        fye=base.fye,
        afs=base.afs,
        fiscal_year=base.fiscal_year,
        fiscal_period_focus="Q4" if is_q4 else base.fiscal_period_focus,
        prevrpt=base.prevrpt,
        is_financial_sic=base.is_financial_sic,
        is_derived_q4=is_q4,
        is_derived_quarter=True,
        provenance=MappingProxyType(prov),
        reasons=tuple(dict.fromkeys(reasons)),
    )


def _derive_quarters(
    records: list[FilingPeriodRecord],
    rejections: Counter[str],
    warnings: list[str],
) -> list[FilingPeriodRecord]:
    by_cik_qtrs: dict[tuple[str, int], list[FilingPeriodRecord]] = defaultdict(list)
    reported_by_cik_qtrs: dict[tuple[str, int], list[FilingPeriodRecord]] = defaultdict(list)
    existing_standalone: dict[tuple[str, date, str], FilingPeriodRecord] = {}
    for rec in records:
        by_cik_qtrs[(rec.cik, rec.qtrs)].append(rec)
        reported_by_cik_qtrs[(rec.cik, rec.qtrs)].append(rec)
        if rec.qtrs == 1:
            existing_standalone[(rec.cik, rec.ddate, rec.adsh)] = rec

    reconciled = _reconcile_ytd_rows(records, by_cik_qtrs)
    merged_by_key: dict[tuple[str, date, int, str, datetime], FilingPeriodRecord] = {
        (r.cik, r.ddate, r.qtrs, r.adsh, r.accepted_at): r for r in reconciled
    }
    # Derive in chronological order so newly derived Q2/Q3 remain available only at their
    # own accepted_at timestamps.
    for base in sorted(reconciled, key=lambda r: (r.filed_date, r.accepted_at, r.adsh, r.qtrs)):
        if base.qtrs not in {2, 3, 4}:
            continue
        derived = _derive_single_quarter(
            base,
            by_cik_qtrs=by_cik_qtrs,
            reported_by_cik_qtrs=reported_by_cik_qtrs,
            existing_standalone=existing_standalone,
            rejections=rejections,
            warnings=warnings,
        )
        if derived is not None:
            by_cik_qtrs[(derived.cik, 1)].append(derived)
            dkey = (derived.cik, derived.ddate, derived.qtrs, derived.adsh, derived.accepted_at)
            existing = merged_by_key.get(dkey)
            if existing is not None:
                # Reported fields win on the same filing; derived fills missing additive fields.
                merged_by_key[dkey] = _merge_period_rows([existing, derived])
            else:
                merged_by_key[dkey] = derived
    return list(merged_by_key.values())


# --------------------------------------------------------------------------- Public parsing API


def _record_fingerprint(rec: FilingPeriodRecord) -> tuple[object, ...]:
    vals = tuple(rec.get_value(name) for name in VALUE_FIELDS)
    tags = tuple(
        (name, rec.provenance[name].tag) for name in VALUE_FIELDS if name in rec.provenance
    )
    return (rec.cik, rec.ddate, rec.qtrs, rec.accepted_at, rec.filed_date, rec.form, vals, tags)


def parse_fsds_zips(
    zip_paths: Sequence[Path | str],
    *,
    cik_filter: AbstractSet[str] | None = None,
    cik_aliases: Mapping[str, str] | None = None,
    derive_quarters: bool = True,
    require_primary_statements: bool = False,
) -> SecEdgarParseResult:
    """Parse one or more local SEC FSDS quarterly zips offline into a PIT table."""
    if not zip_paths:
        raise SecEdgarError("zip_paths must contain at least one local FSDS zip path")
    normalized_aliases = normalize_cik_aliases(cik_aliases)
    normalized_filter = (
        {normalize_cik(cik) for cik in cik_filter} if cik_filter is not None else None
    )

    rejections: Counter[str] = Counter()
    warnings: list[str] = []
    source_names: list[str] = []
    raw_by_key: dict[tuple[str, date, int, str], FilingPeriodRecord] = {}

    for raw_path in zip_paths:
        path = Path(raw_path)
        if not path.is_file():
            raise SecEdgarError(f"FSDS archive not found or not a file: {path}")
        source_names.append(str(path))
        try:
            with zipfile.ZipFile(path, "r") as zf:
                present = _validate_archive_members(zf, zip_path=path)
                if require_primary_statements and OPTIONAL_PRE_MEMBER not in present:
                    raise SecEdgarError(
                        f"{path.name}: require_primary_statements=True "
                        f"but {OPTIONAL_PRE_MEMBER} missing"
                    )
                submissions, _ = _read_submissions(
                    zf,
                    cik_filter=normalized_filter,
                    cik_aliases=normalized_aliases,
                    rejections=rejections,
                )
                if not submissions:
                    continue
                tag_map = _read_tags(zf)
                pre_allowed = (
                    _read_pre_allowed(zf, kept_adshs=set(submissions))
                    if require_primary_statements
                    else None
                )
                candidates = _read_num_candidates(
                    zf,
                    submissions=submissions,
                    tag_map=tag_map,
                    pre_allowed=pre_allowed,
                    rejections=rejections,
                )
        except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError) as exc:
            raise SecEdgarError(f"corrupt or unreadable FSDS zip {path}: {exc}") from exc

        for (adsh, ddate, qtrs), bucket in candidates.items():
            meta = submissions[adsh]
            record = _build_record(meta, ddate, qtrs, bucket)
            if record is None:
                rejections["empty_period_skipped"] += 1
                continue
            dedup_key = (record.cik, record.ddate, record.qtrs, record.adsh)
            existing = raw_by_key.get(dedup_key)
            if existing is not None:
                if _record_fingerprint(existing) != _record_fingerprint(record):
                    raise SecEdgarError(
                        f"conflicting duplicate filing across archives: {dedup_key}"
                    )
                warnings.append(f"duplicate identical period skipped: {dedup_key}")
                continue
            raw_by_key[dedup_key] = record

    records = list(raw_by_key.values())
    if derive_quarters and records:
        records = _derive_quarters(records, rejections, warnings)

    records.sort(
        key=lambda r: (r.cik, r.ddate, r.qtrs, r.accepted_at, r.adsh, not r.is_derived_quarter)
    )
    clean_rejections = {k: v for k, v in sorted(rejections.items()) if v > 0}
    return SecEdgarParseResult(
        rows=tuple(records),
        rejections=MappingProxyType(clean_rejections),
        warnings=tuple(warnings),
        source_zips=tuple(source_names),
    )


def parse_fsds_zip(
    zip_path: Path | str,
    *,
    cik_filter: AbstractSet[str] | None = None,
    cik_aliases: Mapping[str, str] | None = None,
    derive_quarters: bool = True,
    require_primary_statements: bool = False,
) -> SecEdgarParseResult:
    """Parse a single local SEC FSDS quarterly zip offline."""
    return parse_fsds_zips(
        (zip_path,),
        cik_filter=cik_filter,
        cik_aliases=cik_aliases,
        derive_quarters=derive_quarters,
        require_primary_statements=require_primary_statements,
    )


# --------------------------------------------------------------------------- PIT deduplication


def _passes_pit_cutoff(
    row: FilingPeriodRecord,
    *,
    cutoff_utc: datetime | None,
    decision_session: date | None,
) -> bool:
    if cutoff_utc is not None and row.accepted_at > cutoff_utc:
        return False
    if decision_session is not None:
        if row.filed_date >= decision_session:
            return False
        if row.accepted_at.astimezone(EASTERN_TZ).date() >= decision_session:
            return False
    return True


def deduplicate_pit_rows(
    rows: Sequence[FilingPeriodRecord],
    *,
    as_of: datetime | None = None,
    decision_session: date | None = None,
    mode: Literal["first_filed", "latest_as_of"] = "first_filed",
) -> tuple[FilingPeriodRecord, ...]:
    """Deduplicate per ``(cik, ddate, qtrs, canonical_field)`` without using ``prevrpt``.

    - ``mode="first_filed"`` (default): strictly ``ORDER BY filed_date ASC, accepted_at ASC,
      adsh ASC`` keeping the earliest filing known by the cutoff.
    - ``mode="latest_as_of"``: filters strictly to ``<= as_of`` first, then keeps the latest
      ``(filed_date, accepted_at, adsh)`` per field (amendments appear only at their own
      ``accepted_at``).
    """
    if mode not in {"first_filed", "latest_as_of"}:
        raise SecEdgarError(f"unsupported PIT deduplication mode: {mode!r}")
    cutoff_utc = _require_aware_utc(as_of, name="as_of") if as_of is not None else None
    if mode == "latest_as_of" and cutoff_utc is None and decision_session is None:
        raise SecEdgarError("latest_as_of mode requires an explicit as_of or decision_session")

    grouped: dict[tuple[str, date, int], list[FilingPeriodRecord]] = defaultdict(list)
    for row in rows:
        if _passes_pit_cutoff(row, cutoff_utc=cutoff_utc, decision_session=decision_session):
            grouped[(row.cik, row.ddate, row.qtrs)].append(row)

    results: list[FilingPeriodRecord] = []
    reverse = mode == "latest_as_of"
    for key in sorted(grouped):
        period_rows = grouped[key]
        period_rows.sort(
            key=lambda r: (r.filed_date, r.accepted_at, r.adsh),
            reverse=reverse,
        )
        results.append(_merge_period_rows(period_rows))
    return tuple(results)


def _merge_period_rows(ordered_rows: Sequence[FilingPeriodRecord]) -> FilingPeriodRecord:
    """Select the first available value per canonical field from pre-sorted period rows."""
    anchor = ordered_rows[0]
    values: dict[str, Decimal | None] = dict.fromkeys(VALUE_FIELDS)
    prov: dict[str, FieldProvenance] = {}
    reasons: list[str] = list(anchor.reasons)
    eps_basis: str | None = None
    wtd_shares_basis: str | None = None
    is_derived_q4 = anchor.is_derived_q4
    is_derived_quarter = anchor.is_derived_quarter
    max_accepted = anchor.accepted_at
    max_filed = anchor.filed_date
    used_any = False

    for field_name in VALUE_FIELDS:
        for row in ordered_rows:
            val = row.get_value(field_name)
            item_prov = row.provenance.get(field_name)
            if val is not None and item_prov is not None:
                values[field_name] = val
                prov[field_name] = item_prov
                max_accepted = max(max_accepted, item_prov.accepted_at)
                max_filed = max(max_filed, item_prov.filed_date)
                if field_name == "eps_diluted":
                    eps_basis = row.eps_basis
                if field_name == "weighted_avg_diluted_shares":
                    wtd_shares_basis = row.wtd_shares_basis
                if item_prov.derived:
                    is_derived_quarter = True
                    if "DERIVED_Q4" in item_prov.reasons:
                        is_derived_q4 = True
                used_any = True
                break

    if not used_any:
        return anchor

    # Keep anchor's filing identity, while advancing row-level availability to max field clock
    # so a merged record never claims an earlier accepted_at than any field it holds.
    return _record_from_values(
        values,
        cik=anchor.cik,
        source_cik=anchor.source_cik,
        fiscal_period=anchor.fiscal_period,
        ddate=anchor.ddate,
        qtrs=anchor.qtrs,
        period_label="Q4" if is_derived_q4 and anchor.qtrs == 1 else anchor.period_label,
        accepted_at=max_accepted,
        filed_date=max_filed,
        adsh=anchor.adsh,
        form=anchor.form,
        sic=anchor.sic,
        fye=anchor.fye,
        afs=anchor.afs,
        fiscal_year=anchor.fiscal_year,
        fiscal_period_focus=anchor.fiscal_period_focus,
        prevrpt=anchor.prevrpt,
        is_financial_sic=anchor.is_financial_sic,
        eps_basis=eps_basis,
        wtd_shares_basis=wtd_shares_basis,
        is_derived_q4=is_derived_q4,
        is_derived_quarter=is_derived_quarter,
        provenance=MappingProxyType(prov),
        reasons=tuple(dict.fromkeys(reasons)),
    )


# --------------------------------------------------------------------------- Split adjustment


def _cumulative_split_factor(
    events: Iterable[SplitEvent],
    *,
    basis_date: date,
    as_of: date,
    known_at: datetime,
    symbol: str | None = None,
) -> Fraction:
    if type(basis_date) is not date or type(as_of) is not date:
        raise SecEdgarError("basis_date and as_of must be date instances")
    if basis_date > as_of:
        raise SecEdgarError(f"basis_date ({basis_date}) > as_of ({as_of})")
    cutoff_utc = _require_aware_utc(known_at, name="known_at")

    seen_dates: set[date] = set()
    factor = Fraction(1)
    for event in events:
        if not isinstance(event, SplitEvent):
            raise SecEdgarError("events must contain only SplitEvent instances")
        if symbol is not None and event.symbol != symbol:
            raise SecEdgarError(f"split event symbol {event.symbol} != expected {symbol}")
        if event.effective_session in seen_dates:
            raise SecEdgarError(f"duplicate split event session: {event.effective_session}")
        seen_dates.add(event.effective_session)
        if basis_date < event.effective_session <= as_of:
            if event.known_at > cutoff_utc:
                raise SecEdgarError(
                    f"effective split {event.effective_session} "
                    f"not known by {cutoff_utc.isoformat()}"
                )
            factor *= Fraction(event.new_shares, event.old_shares)
    return factor


def _to_exact_decimal(value: Decimal | float | int, *, name: str) -> Decimal:
    if isinstance(value, bool):
        raise SecEdgarError(f"{name} must be numeric, not bool")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise SecEdgarError(f"{name} must be finite")
        dec = Decimal(str(value))
    else:
        raise SecEdgarError(f"{name} must be Decimal, int, or float")
    if not dec.is_finite():
        raise SecEdgarError(f"{name} must be finite")
    return dec


def _apply_fraction(value: Decimal, factor: Fraction, *, invert: bool) -> Decimal:
    num, den = (
        (factor.denominator, factor.numerator)
        if invert
        else (
            factor.numerator,
            factor.denominator,
        )
    )
    if num == den:
        return value
    return (value * Decimal(num)) / Decimal(den)


def adjust_shares_for_splits(
    shares: Decimal | float | int,
    *,
    share_basis_date: date,
    as_of: date,
    known_at: datetime,
    events: Iterable[SplitEvent],
    symbol: str | None = None,
) -> Decimal:
    """Adjust historical ending share count forward to ``as_of`` using exact split ratios."""
    base = _to_exact_decimal(shares, name="shares")
    if base <= 0:
        raise SecEdgarError("shares must be positive")
    factor = _cumulative_split_factor(
        events,
        basis_date=share_basis_date,
        as_of=as_of,
        known_at=known_at,
        symbol=symbol,
    )
    return _apply_fraction(base, factor, invert=False)


def adjust_per_share_for_splits(
    value: Decimal | float | int,
    *,
    period_end: date,
    as_of: date,
    known_at: datetime,
    events: Iterable[SplitEvent],
    symbol: str | None = None,
) -> Decimal:
    """Adjust historical per-share metric (e.g. EPS) forward to ``as_of`` split basis."""
    base = _to_exact_decimal(value, name="per_share_value")
    factor = _cumulative_split_factor(
        events,
        basis_date=period_end,
        as_of=as_of,
        known_at=known_at,
        symbol=symbol,
    )
    return _apply_fraction(base, factor, invert=True)


# --------------------------------------------------------------------------- Factor v2 inputs


def compute_enterprise_value(
    *,
    raw_close: float | Decimal,
    shares_outstanding: Decimal | None,
    total_debt: Decimal | None,
    ev_cash: Decimal | None,
) -> tuple[Decimal | None, tuple[str, ...]]:
    """Compute ``EV = MarketCap_raw + TotalDebt - Cash``, failing closed with explicit reasons."""
    reasons: list[str] = []
    close = _to_exact_decimal(raw_close, name="raw_close")
    if close <= 0:
        return None, ("NON_POSITIVE_RAW_CLOSE",)
    if shares_outstanding is None or shares_outstanding <= 0:
        reasons.append("MISSING_SHARES_FOR_EV")
    if total_debt is None:
        reasons.append("MISSING_TOTAL_DEBT_FOR_EV")
    if ev_cash is None:
        reasons.append("MISSING_CASH_FOR_EV")
    if shares_outstanding is None or total_debt is None or ev_cash is None or reasons:
        return None, tuple(reasons)
    ev = (close * shares_outstanding) + total_debt - ev_cash
    if ev <= 0:
        return None, ("NON_POSITIVE_EV",)
    return ev, ()


def _sum_ttm_field(
    ttm_records: Sequence[FilingPeriodRecord],
    field_name: str,
    *,
    allow_all_missing: bool = False,
) -> tuple[Decimal | None, FieldProvenance | None, str | None]:
    present = [(r.get_value(field_name), r.provenance.get(field_name)) for r in ttm_records]
    non_null = [(v, p) for v, p in present if v is not None and p is not None]
    if not non_null:
        return None, None, None if allow_all_missing else f"MISSING_TTM_{field_name.upper()}"
    if len(non_null) != len(ttm_records):
        return None, None, f"PARTIAL_TTM_{field_name.upper()}"
    total = sum((v for v, _ in non_null), Decimal(0))
    adshs = tuple(dict.fromkeys(p.adsh for _, p in non_null))
    tags = tuple(dict.fromkeys(p.tag for _, p in non_null))
    prov = FieldProvenance(
        field_name=field_name,
        tag=tags[0] if len(tags) == 1 and len(ttm_records) == 1 else f"TTM:{'+'.join(tags)}",
        adsh=ttm_records[-1].adsh,
        filed_date=max(p.filed_date for _, p in non_null),
        accepted_at=max(p.accepted_at for _, p in non_null),
        uom="USD",
        derived=len(ttm_records) > 1 or any(p.derived for _, p in non_null),
        component_adshs=adshs,
    )
    return total, prov, None


def _select_ttm_records(
    deduped: Sequence[FilingPeriodRecord],
    *,
    cik: str,
) -> tuple[list[FilingPeriodRecord], list[str]]:
    q1_rows = sorted(
        (r for r in deduped if r.cik == cik and r.qtrs == 1),
        key=lambda r: r.ddate,
    )
    q4_rows = sorted(
        (r for r in deduped if r.cik == cik and r.qtrs == 4),
        key=lambda r: r.ddate,
    )
    latest_q1 = q1_rows[-1] if q1_rows else None
    latest_q4 = q4_rows[-1] if q4_rows else None

    if latest_q4 is not None and (latest_q1 is None or latest_q4.ddate >= latest_q1.ddate):
        return [latest_q4], []
    if len(q1_rows) < 4:
        return [], ["MISSING_TTM_QUARTERS"]

    last_four = q1_rows[-4:]
    for idx in range(1, 4):
        if _months_diff(last_four[idx].ddate, last_four[idx - 1].ddate) != 3:
            return [], ["NON_CONSECUTIVE_TTM_QUARTERS"]
    return last_four, []


def _compute_wc_accruals(
    ttm_records: Sequence[FilingPeriodRecord],
    reasons: list[str],
) -> tuple[Decimal | None, dict[str, FieldProvenance]]:
    """Compute Ball et al. (2016) working-capital accruals from cash-flow lines.

    Positive XBRL raw values on ``IncreaseDecreaseIn*`` asset tags (``crdr='C'``)
    indicate asset increases (positive accrual); positive raw values on liability
    tags (``crdr='D'``) indicate liability increases (negative accrual).
    """
    if not ttm_records:
        return None, {}
    delta_vals: dict[str, Decimal] = {}
    delta_prov: dict[str, FieldProvenance] = {}
    for name in _ALL_CF_DELTA_FIELDS:
        val, prov, err = _sum_ttm_field(ttm_records, name, allow_all_missing=True)
        if err is not None:
            reasons.append(err)
            return None, {}
        if val is not None and prov is not None:
            delta_vals[name] = val
            delta_prov[name] = prov

    asset_sum = sum((delta_vals[n] for n in _CF_ASSET_DELTA_FIELDS if n in delta_vals), Decimal(0))
    has_asset = any(n in delta_vals for n in _CF_ASSET_DELTA_FIELDS)

    has_sep_liab = any(n in delta_vals for n in _CF_LIAB_DELTA_FIELDS_SEPARATE)
    if has_sep_liab:
        liab_sum = sum(
            (delta_vals[n] for n in _CF_LIAB_DELTA_FIELDS_SEPARATE if n in delta_vals),
            Decimal(0),
        )
        has_liab = True
    elif _CF_LIAB_DELTA_COMBINED in delta_vals:
        liab_sum = delta_vals[_CF_LIAB_DELTA_COMBINED]
        has_liab = True
    else:
        liab_sum = Decimal(0)
        has_liab = False

    if _CF_DEFERRED_REV_FIELD in delta_vals:
        liab_sum += delta_vals[_CF_DEFERRED_REV_FIELD]
        has_liab = True

    if not (has_asset and has_liab):
        reasons.append("MISSING_WC_ACCRUAL_LINES")
        return None, {}
    return asset_sum - liab_sum, delta_prov


def _resolve_ev_cash(
    bs: FilingPeriodRecord | None,
    reasons: list[str],
    prov: dict[str, FieldProvenance],
) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    if bs is None:
        return None, None, None
    cash = bs.cash_and_equivalents
    cash_sti = bs.cash_and_short_term_investments
    if bs.cash_and_equivalents is not None and "cash_and_equivalents" in bs.provenance:
        prov["cash_and_equivalents"] = bs.provenance["cash_and_equivalents"]
    if (
        bs.cash_and_short_term_investments is not None
        and "cash_and_short_term_investments" in bs.provenance
    ):
        prov["cash_and_short_term_investments"] = bs.provenance["cash_and_short_term_investments"]
    if cash_sti is not None:
        return cash, cash_sti, cash_sti
    if cash is not None:
        reasons.append("EV_CASH_EXCLUDES_STI")
        return cash, None, cash
    reasons.append("MISSING_CASH_FOR_EV")
    return None, None, None


def _resolve_quality(
    *,
    is_fin: bool,
    assets: Decimal | None,
    ttm_gp: Decimal | None,
    ttm_sga: Decimal | None,
    ttm_rd: Decimal | None,
    rd_err: str | None,
    ttm_ebit: Decimal | None,
    wc_accruals: Decimal | None,
    reasons: list[str],
) -> tuple[Decimal | None, Decimal | None, Decimal | None, Literal["cbop", "op_a_fallback"] | None]:
    if is_fin:
        reasons.append("NO_GROSS_PROFIT_FINANCIAL")
        return None, None, None, None
    if assets is None or assets <= 0:
        reasons.append("MISSING_ASSETS" if assets is None else "NON_POSITIVE_ASSETS")
        return None, None, None, None

    if ttm_rd is not None:
        rd_addback: Decimal | None = ttm_rd
    elif rd_err is None:
        rd_addback = Decimal(0)
        reasons.append("RD_NOT_REPORTED_ZERO_ADDBACK")
    else:
        rd_addback = None

    cbop: Decimal | None = None
    if (
        ttm_gp is not None
        and ttm_sga is not None
        and rd_addback is not None
        and wc_accruals is not None
    ):
        cbop = (ttm_gp - ttm_sga + rd_addback - wc_accruals) / assets

    op_a: Decimal | None = None
    if ttm_ebit is not None and rd_addback is not None:
        op_a = (ttm_ebit + rd_addback) / assets

    if cbop is not None:
        return cbop, op_a, cbop, "cbop"
    if op_a is not None:
        reasons.append("QUALITY_FALLBACK_OPA")
        return None, op_a, op_a, "op_a_fallback"
    reasons.append("MISSING_QUALITY")
    return None, None, None, None


def _resolve_shares_for_snapshot(
    *,
    bs: FilingPeriodRecord | None,
    latest_flow: FilingPeriodRecord | None,
    split_events: tuple[SplitEvent, ...],
    as_of_date: date,
    cutoff_utc: datetime,
    share_basis_symbol: str | None,
    external_dei_shares: Decimal | None,
    allow_wtd_avg_shares_fallback: bool,
    reasons: list[str],
    prov: dict[str, FieldProvenance],
) -> tuple[Decimal | None, Decimal | None, str | None, Decimal | None, Decimal | None]:
    raw_shares = bs.common_stock_shares_outstanding if bs is not None else None
    wtd_dil = latest_flow.weighted_avg_diluted_shares if latest_flow is not None else None
    wtd_bas = latest_flow.weighted_avg_basic_shares if latest_flow is not None else None
    if bs is not None and "common_stock_shares_outstanding" in bs.provenance:
        prov["common_stock_shares_outstanding"] = bs.provenance["common_stock_shares_outstanding"]

    shares_basis: str | None = None
    chosen: Decimal | None = None
    basis_date: date | None = None
    if raw_shares is not None and bs is not None:
        chosen = raw_shares
        shares_basis = "common_stock_outstanding"
        basis_date = bs.ddate
    elif external_dei_shares is not None:
        chosen = _to_exact_decimal(external_dei_shares, name="external_dei_shares")
        if chosen <= 0:
            raise SecEdgarError("external_dei_shares must be positive")
        shares_basis = "dei_external"
        basis_date = bs.ddate if bs is not None else as_of_date
        reasons.append("SHARES_FROM_EXTERNAL_DEI")
    elif allow_wtd_avg_shares_fallback and wtd_dil is not None and latest_flow is not None:
        chosen = wtd_dil
        shares_basis = "weighted_avg_diluted_fallback"
        basis_date = latest_flow.ddate
        reasons.append("SHARES_WTD_AVG_FALLBACK")
    else:
        reasons.append("NO_PIT_SHARES_IN_FSDS")

    adjusted: Decimal | None = None
    if chosen is not None and basis_date is not None:
        adjusted = (
            adjust_shares_for_splits(
                chosen,
                share_basis_date=basis_date,
                as_of=as_of_date,
                known_at=cutoff_utc,
                events=split_events,
                symbol=share_basis_symbol,
            )
            if split_events
            else chosen
        )
    return raw_shares, adjusted, shares_basis, wtd_dil, wtd_bas


def _empty_ttm_snapshot(
    canonical_cik: str,
    cutoff_utc: datetime,
    mode: Literal["first_filed", "latest_as_of"],
) -> TtmFundamentalSnapshot:
    return TtmFundamentalSnapshot(
        cik=canonical_cik,
        source_cik=canonical_cik,
        as_of=cutoff_utc,
        mode=mode,
        latest_ddate=None,
        latest_filed_date=None,
        latest_accepted_at=None,
        latest_adsh=None,
        sic=None,
        is_financial_sic=False,
        ttm_quarters=(),
        ttm_adshs=(),
        assets=None,
        ttm_revenue=None,
        ttm_gross_profit=None,
        ttm_sga_expense=None,
        ttm_rd_expense=None,
        ttm_operating_income=None,
        ttm_wc_accruals=None,
        cbop=None,
        op_a_fallback=None,
        quality_value=None,
        quality_basis=None,
        total_debt=None,
        cash_and_equivalents=None,
        cash_and_short_term_investments=None,
        ev_cash=None,
        shares_outstanding_raw=None,
        shares_outstanding_adjusted=None,
        shares_basis=None,
        weighted_avg_diluted_shares=None,
        weighted_avg_basic_shares=None,
        eps_diluted=None,
        eps_diluted_adjusted=None,
        eps_basis=None,
        eps_basic=None,
        inventory_net=None,
        stale=True,
        reasons=("NO_FILINGS_AS_OF",),
        provenance=MappingProxyType({}),
    )


def _aggregate_ttm_flows(
    ttm_records: Sequence[FilingPeriodRecord],
    reasons: list[str],
    prov: dict[str, FieldProvenance],
) -> tuple[
    Decimal | None,
    Decimal | None,
    Decimal | None,
    Decimal | None,
    str | None,
    Decimal | None,
    Decimal | None,
]:
    if not ttm_records:
        return None, None, None, None, None, None, None
    ttm_rev, rev_p, rev_err = _sum_ttm_field(ttm_records, "revenue")
    ttm_gp, gp_p, gp_err = _sum_ttm_field(ttm_records, "gross_profit")
    ttm_sga, sga_p, sga_err = _sum_ttm_field(ttm_records, "sga_expense")
    ttm_rd, rd_p, rd_err = _sum_ttm_field(ttm_records, "rd_expense", allow_all_missing=True)
    ttm_ebit, ebit_p, ebit_err = _sum_ttm_field(ttm_records, "operating_income")
    for key, item in (
        ("revenue", rev_p),
        ("gross_profit", gp_p),
        ("sga_expense", sga_p),
        ("rd_expense", rd_p),
        ("operating_income", ebit_p),
    ):
        if item is not None:
            prov[key] = item
    for err in (rev_err, gp_err, sga_err, rd_err, ebit_err):
        if err is not None:
            reasons.append(err)
    wc_accruals, wc_prov = _compute_wc_accruals(ttm_records, reasons)
    prov.update(wc_prov)
    return ttm_rev, ttm_gp, ttm_sga, ttm_rd, rd_err, ttm_ebit, wc_accruals


def build_ttm_snapshot(
    rows: Sequence[FilingPeriodRecord],
    *,
    cik: str,
    as_of: datetime,
    mode: Literal["first_filed", "latest_as_of"] = "first_filed",
    decision_session: date | None = None,
    split_events: Iterable[SplitEvent] = (),
    share_basis_symbol: str | None = None,
    max_staleness_days: int = DEFAULT_MAX_STALENESS_DAYS,
    external_dei_shares: Decimal | None = None,
    allow_wtd_avg_shares_fallback: bool = False,
) -> TtmFundamentalSnapshot:
    """Build causal TTM ``factor_ranker_v2`` inputs for one CIK as of ``as_of``."""
    canonical_cik = normalize_cik(cik)
    cutoff_utc = _require_aware_utc(as_of, name="as_of")
    as_of_date = decision_session or cutoff_utc.astimezone(EASTERN_TZ).date()
    events_tuple = tuple(split_events)

    deduped = deduplicate_pit_rows(
        [r for r in rows if r.cik == canonical_cik],
        as_of=cutoff_utc,
        decision_session=decision_session,
        mode=mode,
    )
    if not deduped:
        return _empty_ttm_snapshot(canonical_cik, cutoff_utc, mode)

    reasons: list[str] = []
    prov: dict[str, FieldProvenance] = {}
    bs_rows = sorted((r for r in deduped if r.qtrs == 0), key=lambda r: r.ddate)
    bs = bs_rows[-1] if bs_rows else None
    ttm_records, ttm_errs = _select_ttm_records(deduped, cik=canonical_cik)
    reasons.extend(ttm_errs)

    latest_any = max(deduped, key=lambda r: (r.ddate, r.accepted_at, r.adsh))
    latest_flow = ttm_records[-1] if ttm_records else None
    is_fin = _is_financial_sic(latest_any.sic)
    stale = (as_of_date - latest_any.filed_date).days > max_staleness_days
    if stale:
        reasons.append("STALE_FILING")

    assets = bs.assets if bs is not None else None
    total_debt = bs.total_debt if bs is not None else None
    inv_net = bs.inventory_net if bs is not None else None
    if bs is not None:
        for bs_field in ("assets", "total_debt", "inventory_net"):
            if bs.get_value(bs_field) is not None and bs_field in bs.provenance:
                prov[bs_field] = bs.provenance[bs_field]
        if total_debt is None:
            reasons.append("NO_DEBT_REPORTED")

    cash, cash_sti, ev_cash = _resolve_ev_cash(bs, reasons, prov)
    ttm_rev, ttm_gp, ttm_sga, ttm_rd, rd_err, ttm_ebit, wc_accruals = _aggregate_ttm_flows(
        ttm_records, reasons, prov
    )
    cbop, op_a, quality_val, quality_basis = _resolve_quality(
        is_fin=is_fin,
        assets=assets,
        ttm_gp=ttm_gp,
        ttm_sga=ttm_sga,
        ttm_rd=ttm_rd,
        rd_err=rd_err,
        ttm_ebit=ttm_ebit,
        wc_accruals=wc_accruals,
        reasons=reasons,
    )
    raw_shares, adj_shares, shares_basis, wtd_dil, wtd_bas = _resolve_shares_for_snapshot(
        bs=bs,
        latest_flow=latest_flow,
        split_events=events_tuple,
        as_of_date=as_of_date,
        cutoff_utc=cutoff_utc,
        share_basis_symbol=share_basis_symbol,
        external_dei_shares=external_dei_shares,
        allow_wtd_avg_shares_fallback=allow_wtd_avg_shares_fallback,
        reasons=reasons,
        prov=prov,
    )
    eps_dil = latest_flow.eps_diluted if latest_flow is not None else None
    eps_adj = (
        adjust_per_share_for_splits(
            eps_dil,
            period_end=latest_flow.ddate,
            as_of=as_of_date,
            known_at=cutoff_utc,
            events=events_tuple,
            symbol=share_basis_symbol,
        )
        if eps_dil is not None and latest_flow is not None and events_tuple
        else eps_dil
    )
    return TtmFundamentalSnapshot(
        cik=canonical_cik,
        source_cik=latest_any.source_cik,
        as_of=cutoff_utc,
        mode=mode,
        latest_ddate=latest_any.ddate,
        latest_filed_date=latest_any.filed_date,
        latest_accepted_at=latest_any.accepted_at,
        latest_adsh=latest_any.adsh,
        sic=latest_any.sic,
        is_financial_sic=is_fin,
        ttm_quarters=tuple(r.ddate for r in ttm_records),
        ttm_adshs=tuple(dict.fromkeys(r.adsh for r in ttm_records)),
        assets=assets,
        ttm_revenue=ttm_rev,
        ttm_gross_profit=ttm_gp,
        ttm_sga_expense=ttm_sga,
        ttm_rd_expense=ttm_rd,
        ttm_operating_income=ttm_ebit,
        ttm_wc_accruals=wc_accruals,
        cbop=cbop,
        op_a_fallback=op_a,
        quality_value=quality_val,
        quality_basis=quality_basis,
        total_debt=total_debt,
        cash_and_equivalents=cash,
        cash_and_short_term_investments=cash_sti,
        ev_cash=ev_cash,
        shares_outstanding_raw=raw_shares,
        shares_outstanding_adjusted=adj_shares,
        shares_basis=shares_basis,
        weighted_avg_diluted_shares=wtd_dil,
        weighted_avg_basic_shares=wtd_bas,
        eps_diluted=eps_dil,
        eps_diluted_adjusted=eps_adj,
        eps_basis=latest_flow.eps_basis if latest_flow is not None else None,
        eps_basic=latest_flow.eps_basic if latest_flow is not None else None,
        inventory_net=inv_net,
        stale=stale,
        reasons=tuple(dict.fromkeys(reasons)),
        provenance=MappingProxyType(prov),
    )
