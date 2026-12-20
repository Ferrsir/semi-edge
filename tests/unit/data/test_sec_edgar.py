"""Offline synthetic unit and safety tests for ``semiedge.data.sec_edgar`` (#284)."""

from __future__ import annotations

import ast
import zipfile
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from semiedge.data import sec_edgar
from semiedge.data.sec_edgar import (
    FieldProvenance,
    FilingPeriodRecord,
    SecEdgarError,
    adjust_per_share_for_splits,
    adjust_shares_for_splits,
    build_ttm_snapshot,
    compute_enterprise_value,
    deduplicate_pit_rows,
    normalize_cik,
    normalize_cik_aliases,
    parse_fsds_zip,
    parse_fsds_zips,
)
from semiedge.data.splits import SplitEvent
from semiedge.strategy.factor_ranker_v2 import CandidateRow

SUB_HEADER = (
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
    "afs",
    "countryinc",
    "nciks",
)
TAG_HEADER = ("tag", "version", "custom", "iord", "crdr")
NUM_HEADER = ("adsh", "tag", "version", "ddate", "qtrs", "uom", "segments", "coreg", "value")
PRE_HEADER = ("adsh", "stmt", "inpth", "tag", "version")


def _tsv(header: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    lines = ["\t".join(header)]
    lines.extend("\t".join("" if cell is None else str(cell) for cell in row) for row in rows)
    return "\n".join(lines) + "\n"


def _write_fsds_zip(
    path: Path,
    *,
    sub_rows: Sequence[Sequence[object]],
    tag_rows: Sequence[Sequence[object]],
    num_rows: Sequence[Sequence[object]],
    pre_rows: Sequence[Sequence[object]] | None = None,
    sub_header: Sequence[str] = SUB_HEADER,
    tag_header: Sequence[str] = TAG_HEADER,
    num_header: Sequence[str] = NUM_HEADER,
    include_members: Sequence[str] = ("sub.txt", "tag.txt", "num.txt"),
    extra_members: Mapping[str, str] | None = None,
) -> Path:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if "sub.txt" in include_members:
            zf.writestr("sub.txt", _tsv(sub_header, sub_rows))
        if "tag.txt" in include_members:
            zf.writestr("tag.txt", _tsv(tag_header, tag_rows))
        if "num.txt" in include_members:
            zf.writestr("num.txt", _tsv(num_header, num_rows))
        if pre_rows is not None:
            zf.writestr("pre.txt", _tsv(PRE_HEADER, pre_rows))
        if extra_members:
            for name, content in extra_members.items():
                zf.writestr(name, content)
    return path


def _sub_row(
    adsh: str,
    cik: str = "1045810",
    *,
    sic: str = "3674",
    fye: str = "0131",
    form: str = "10-K",
    period: str = "20260131",
    fy: str = "2026",
    fp: str = "FY",
    filed: str = "20260225",
    accepted: str = "2026-02-25 16:42:00.0",
    prevrpt: str = "0",
    afs: str = "1-LAF",
    countryinc: str = "US",
    nciks: str = "1",
) -> tuple[str, ...]:
    return (
        adsh,
        cik,
        sic,
        fye,
        form,
        period,
        fy,
        fp,
        filed,
        accepted,
        prevrpt,
        afs,
        countryinc,
        nciks,
    )


def _std_tags(version: str = "us-gaap/2025") -> list[tuple[str, str, str, str, str]]:
    return [
        ("RevenueFromContractWithCustomerExcludingAssessedTax", version, "0", "D", "C"),
        ("Revenues", version, "0", "D", "C"),
        ("CostOfRevenue", version, "0", "D", "D"),
        ("CostOfGoodsAndServicesSold", version, "0", "D", "D"),
        (
            "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
            version,
            "0",
            "D",
            "D",
        ),
        ("GrossProfit", version, "0", "D", "C"),
        ("SellingGeneralAndAdministrativeExpense", version, "0", "D", "D"),
        ("SellingAndMarketingExpense", version, "0", "D", "D"),
        ("GeneralAndAdministrativeExpense", version, "0", "D", "D"),
        ("ResearchAndDevelopmentExpense", version, "0", "D", "D"),
        ("OperatingIncomeLoss", version, "0", "D", "C"),
        ("EarningsPerShareDiluted", version, "0", "D", ""),
        ("EarningsPerShareBasic", version, "0", "D", ""),
        ("WeightedAverageNumberOfDilutedSharesOutstanding", version, "0", "D", ""),
        ("WeightedAverageNumberOfSharesOutstandingBasic", version, "0", "D", ""),
        ("NetCashProvidedByUsedInOperatingActivities", version, "0", "D", "D"),
        ("IncreaseDecreaseInAccountsReceivable", version, "0", "D", "C"),
        ("IncreaseDecreaseInInventories", version, "0", "D", "C"),
        ("IncreaseDecreaseInAccountsPayable", version, "0", "D", "D"),
        ("IncreaseDecreaseInAccruedLiabilities", version, "0", "D", "D"),
        ("Assets", version, "0", "I", "D"),
        ("CashAndCashEquivalentsAtCarryingValue", version, "0", "I", "D"),
        ("ShortTermInvestments", version, "0", "I", "D"),
        ("CashCashEquivalentsAndShortTermInvestments", version, "0", "I", "D"),
        ("LongTermDebtNoncurrent", version, "0", "I", "C"),
        ("LongTermDebtCurrent", version, "0", "I", "C"),
        ("LongTermDebt", version, "0", "I", "C"),
        ("DebtCurrent", version, "0", "I", "C"),
        ("ShortTermBorrowings", version, "0", "I", "C"),
        ("InventoryNet", version, "0", "I", "D"),
        ("InventoryRawMaterials", version, "0", "I", "D"),
        ("CommonStockSharesOutstanding", version, "0", "I", ""),
        ("CommonStockSharesIssued", version, "0", "I", ""),
    ]


def test_module_has_no_network_imports() -> None:
    src_path = Path(sec_edgar.__file__)
    tree = ast.parse(src_path.read_text(encoding="utf-8"))
    forbidden = {"urllib", "http", "requests", "httpx", "socket", "aiohttp"}
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            imported.add(node.module.split(".")[0])
    assert imported.isdisjoint(forbidden)


def test_normalize_cik_and_aliases_validation() -> None:
    assert normalize_cik("2488") == "0000002488"
    assert normalize_cik("0001045810") == "0001045810"
    for bad in ("", "abc", "-1", "12345678901", "12.3"):
        with pytest.raises(SecEdgarError):
            normalize_cik(bad)
    aliases = normalize_cik_aliases({"96021": "2134688"})
    assert aliases == {"0000096021": "0002134688"}
    with pytest.raises(SecEdgarError, match="self-referential"):
        normalize_cik_aliases({"96021": "0000096021"})
    with pytest.raises(SecEdgarError, match="chained or cyclic"):
        normalize_cik_aliases({"1": "2", "2": "3"})


def test_filters_segments_coreg_fpi_decoy_uom_and_custom_tags(tmp_path: Path) -> None:
    zpath = _write_fsds_zip(
        tmp_path / "2026q1.zip",
        sub_rows=[
            _sub_row("0001-26-000001", "1045810", form="10-K"),
            # FPI traps: STM/ARM file us-gaap in USD on 20-F/6-K; ASML has blank countryinc + EUR.
            _sub_row("0002-26-000001", "932787", form="20-F", countryinc="NL"),
            _sub_row("0003-26-000001", "1973239", form="6-K", countryinc="GB"),
            _sub_row("0004-26-000001", "937966", form="20-F", countryinc=""),
            _sub_row("0005-26-000001", "1046179", form="6-K", countryinc=""),
            _sub_row("0006-26-000001", "999999", form="10-KT"),
        ],
        tag_rows=[
            *_std_tags(),
            ("Revenues", "ifrs/2025", "0", "D", "C"),
            ("Revenues", "0001-26-000001", "1", "D", "C"),
            ("InventoriesNet", "us-gaap/2025", "0", "I", "D"),
        ],
        num_rows=[
            # Valid consolidated rows
            (
                "0001-26-000001",
                "Revenues",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "",
                "",
                "215938",
            ),
            (
                "0001-26-000001",
                "CostOfRevenue",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "",
                "",
                "62475",
            ),
            # Decoy COGS (banned)
            (
                "0001-26-000001",
                "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "",
                "",
                "50000",
            ),
            # Segmented & coreg rows (must be stripped)
            (
                "0001-26-000001",
                "Revenues",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "ProductAxis=GPU;",
                "",
                "999999",
            ),
            (
                "0001-26-000001",
                "Revenues",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "",
                "SubGuarantor",
                "888888",
            ),
            # InventoryNet valid vs InventorieSNet + component traps
            (
                "0001-26-000001",
                "InventoryNet",
                "us-gaap/2025",
                "20260131",
                "0",
                "USD",
                "",
                "",
                "21403",
            ),
            (
                "0001-26-000001",
                "InventoriesNet",
                "us-gaap/2025",
                "20260131",
                "0",
                "USD",
                "",
                "",
                "99999",
            ),
            (
                "0001-26-000001",
                "InventoryRawMaterials",
                "us-gaap/2025",
                "20260131",
                "0",
                "USD",
                "",
                "",
                "7777",
            ),
            # Decoy CommonStockSharesIssued (TXN 1.9x trap)
            (
                "0001-26-000001",
                "CommonStockSharesIssued",
                "us-gaap/2025",
                "20260131",
                "0",
                "shares",
                "",
                "",
                "1741000000",
            ),
            # EPS stored with uom='USD' (valid), 'USD/shares' (rejected in FSDS)
            (
                "0001-26-000001",
                "EarningsPerShareDiluted",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "",
                "",
                "4.90",
            ),
            (
                "0001-26-000001",
                "EarningsPerShareBasic",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "",
                "",
                "4.93",
            ),
            (
                "0001-26-000001",
                "EarningsPerShareDiluted",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD/shares",
                "",
                "",
                "9.99",
            ),
            # Non-USD, odd qtrs, custom/ifrs, null value, non-positive assets
            ("0001-26-000001", "Assets", "us-gaap/2025", "20260131", "0", "EUR", "", "", "12345"),
            ("0001-26-000001", "Assets", "us-gaap/2025", "20260131", "0", "USD", "", "", "0"),
            ("0001-26-000001", "Revenues", "us-gaap/2025", "20260131", "5", "USD", "", "", "100"),
            ("0001-26-000001", "Revenues", "ifrs/2025", "20260131", "4", "USD", "", "", "100"),
            (
                "0001-26-000001",
                "Revenues",
                "0001-26-000001",
                "20260131",
                "4",
                "USD",
                "",
                "",
                "100",
            ),
            (
                "0001-26-000001",
                "OperatingIncomeLoss",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "",
                "",
                "",
            ),
            # Foreign filers with us-gaap USD rows (must never leak through!)
            ("0002-26-000001", "Revenues", "us-gaap/2025", "20260131", "4", "USD", "", "", "5000"),
            ("0003-26-000001", "Revenues", "us-gaap/2025", "20260131", "4", "USD", "", "", "3000"),
            ("0004-26-000001", "Revenues", "us-gaap/2025", "20260131", "4", "EUR", "", "", "8000"),
        ],
    )
    res = parse_fsds_zip(zpath)
    assert {r.cik for r in res.rows} == {"0001045810"}
    assert res.rejections["excluded_form"] == 5
    assert res.rejections["excluded_segmented"] == 1
    assert res.rejections["excluded_coreg"] == 1
    assert res.rejections["banned_decoy_tag"] == 4
    assert res.rejections["excluded_uom"] == 2
    assert res.rejections["excluded_qtrs"] == 1
    assert res.rejections["excluded_taxonomy"] == 2
    assert res.rejections["null_value"] == 1
    assert res.rejections["non_positive_assets"] == 1

    flow = next(r for r in res.rows if r.qtrs == 4)
    inst = next(r for r in res.rows if r.qtrs == 0)
    assert flow.revenue == Decimal("215938")
    assert flow.cost_of_revenue == Decimal("62475")
    assert flow.gross_profit == Decimal("153463")
    assert "DERIVED_GROSS_PROFIT" in flow.reasons
    assert flow.eps_diluted == Decimal("4.90")
    assert flow.eps_basic == Decimal("4.93")
    assert flow.eps_basis == "diluted"
    assert flow.provenance["revenue"].tag == "Revenues"
    assert flow.provenance["revenue"].adsh == "0001-26-000001"
    assert inst.inventory_net == Decimal("21403")
    assert inst.common_stock_shares_outstanding is None
    assert "NO_PIT_SHARES_IN_FSDS" in inst.reasons
    assert inst.assets is None


def test_per_period_tag_switch_nvda_and_txn(tmp_path: Path) -> None:
    zpath = _write_fsds_zip(
        tmp_path / "switch.zip",
        sub_rows=[
            _sub_row(
                "0001-22-000001",
                "1045810",
                period="20220131",
                fy="2022",
                filed="20220318",
                accepted="2022-03-18 16:00:00.0",
            ),
            _sub_row(
                "0001-23-000001",
                "1045810",
                period="20230131",
                fy="2023",
                filed="20230224",
                accepted="2023-02-24 16:00:00.0",
            ),
            _sub_row(
                "0002-22-000001",
                "97476",
                fye="1231",
                period="20221231",
                fy="2022",
                filed="20230203",
                accepted="2023-02-03 11:00:00",
            ),
            _sub_row(
                "0002-23-000001",
                "97476",
                fye="1231",
                period="20231231",
                fy="2023",
                filed="20240202",
                accepted="2024-02-02 11:07:00.0",
            ),
        ],
        tag_rows=_std_tags(),
        num_rows=[
            # NVDA FY22 dual-tagged (ASC 606 tag wins priority), FY23 reverted to Revenues.
            (
                "0001-22-000001",
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "us-gaap/2025",
                "20220131",
                "4",
                "USD",
                "",
                "",
                "26914",
            ),
            ("0001-22-000001", "Revenues", "us-gaap/2025", "20220131", "4", "USD", "", "", "26914"),
            ("0001-23-000001", "Revenues", "us-gaap/2025", "20230131", "4", "USD", "", "", "26974"),
            # TXN FY22 used CostOfRevenue, FY23 switched to CostOfGoodsAndServicesSold.
            (
                "0002-22-000001",
                "CostOfRevenue",
                "us-gaap/2025",
                "20221231",
                "4",
                "USD",
                "",
                "",
                "6257",
            ),
            (
                "0002-23-000001",
                "CostOfGoodsAndServicesSold",
                "us-gaap/2025",
                "20231231",
                "4",
                "USD",
                "",
                "",
                "6500",
            ),
        ],
    )
    res = parse_fsds_zip(zpath)
    nvda_22 = next(r for r in res.rows if r.cik == "0001045810" and r.ddate == date(2022, 1, 31))
    nvda_23 = next(r for r in res.rows if r.cik == "0001045810" and r.ddate == date(2023, 1, 31))
    assert (
        nvda_22.provenance["revenue"].tag == "RevenueFromContractWithCustomerExcludingAssessedTax"
    )
    assert nvda_23.provenance["revenue"].tag == "Revenues"
    txn_22 = next(r for r in res.rows if r.cik == "0000097476" and r.ddate == date(2022, 12, 31))
    txn_23 = next(r for r in res.rows if r.cik == "0000097476" and r.ddate == date(2023, 12, 31))
    assert txn_22.provenance["cost_of_revenue"].tag == "CostOfRevenue"
    assert txn_23.provenance["cost_of_revenue"].tag == "CostOfGoodsAndServicesSold"


def test_pit_amendment_accepted_timestamp_and_prevrpt_ignored(tmp_path: Path) -> None:
    zpath = _write_fsds_zip(
        tmp_path / "pit.zip",
        sub_rows=[
            # JPM London Whale pattern: 10-Q (prevrpt=0) then 10-Q/A (prevrpt=0), plus DST check.
            _sub_row(
                "0001-12-000001",
                "19617",
                sic="6021",
                fye="1231",
                form="10-Q",
                period="20120331",
                fy="2012",
                fp="Q1",
                filed="20120510",
                accepted="2012-05-10 16:00:00.0",
                prevrpt="0",
            ),
            _sub_row(
                "0001-12-000002",
                "19617",
                sic="6021",
                fye="1231",
                form="10-Q/A",
                period="20120331",
                fy="2012",
                fp="Q1",
                filed="20120809",
                accepted="2012-08-09 16:30:00.0",
                prevrpt="0",
            ),
            # After-hours EST filing: 2026-02-03 18:15 ET -> 2026-02-03 23:15 UTC, filed=20260204.
            _sub_row(
                "0002-26-000001",
                "2488",
                sic="3674",
                fye="1231",
                form="10-K",
                period="20251231",
                fy="2025",
                fp="FY",
                filed="20260204",
                accepted="2026-02-03 18:15:00.0",
                prevrpt="1",
            ),
            # Later comparative filing for AMD FY25 (prevrpt=0) must NOT overwrite first-filed.
            _sub_row(
                "0002-27-000001",
                "2488",
                sic="3674",
                fye="1231",
                form="10-K",
                period="20261231",
                fy="2026",
                fp="FY",
                filed="20270203",
                accepted="2027-02-03 16:00:00.0",
                prevrpt="0",
            ),
        ],
        tag_rows=_std_tags(),
        num_rows=[
            ("0001-12-000001", "Revenues", "us-gaap/2025", "20120331", "1", "USD", "", "", "26712"),
            (
                "0001-12-000001",
                "GrossProfit",
                "us-gaap/2025",
                "20120331",
                "1",
                "USD",
                "",
                "",
                "9999",
            ),
            ("0001-12-000002", "Revenues", "us-gaap/2025", "20120331", "1", "USD", "", "", "26052"),
            # Partial amendment adds OperatingIncomeLoss only at 2012-08-09.
            (
                "0001-12-000002",
                "OperatingIncomeLoss",
                "us-gaap/2025",
                "20120331",
                "1",
                "USD",
                "",
                "",
                "5000",
            ),
            ("0002-26-000001", "Revenues", "us-gaap/2025", "20251231", "4", "USD", "", "", "34639"),
            ("0002-27-000001", "Revenues", "us-gaap/2025", "20251231", "4", "USD", "", "", "35000"),
        ],
    )
    res = parse_fsds_zip(zpath)

    # Financial SIC 6021 must fail closed on GrossProfit even if tag were present.
    jpm_rows = [r for r in res.rows if r.cik == "0000019617"]
    assert len(jpm_rows) == 2
    assert all(
        r.gross_profit is None and "NO_GROSS_PROFIT_FINANCIAL" in r.reasons for r in jpm_rows
    )
    # EDT (-04:00) on 2012-05-10 16:00 -> 20:00 UTC.
    assert jpm_rows[0].accepted_at == datetime(2012, 5, 10, 20, 0, tzinfo=UTC)
    assert jpm_rows[1].accepted_at == datetime(2012, 8, 9, 20, 30, tzinfo=UTC)

    # EST (-05:00) on 2026-02-03 18:15 -> 23:15 UTC.
    amd_first = next(r for r in res.rows if r.adsh == "0002-26-000001")
    assert amd_first.accepted_at == datetime(2026, 2, 3, 23, 15, tzinfo=UTC)
    assert amd_first.filed_date == date(2026, 2, 4)

    # latest_as_of before amendment -> only original 26712 visible.
    before = deduplicate_pit_rows(
        jpm_rows,
        as_of=datetime(2012, 6, 1, 0, 0, tzinfo=UTC),
        mode="latest_as_of",
    )
    assert len(before) == 1
    assert before[0].revenue == Decimal("26712")
    assert before[0].operating_income is None

    # latest_as_of after amendment -> amended 26052 visible.
    after = deduplicate_pit_rows(
        jpm_rows,
        as_of=datetime(2012, 9, 1, 0, 0, tzinfo=UTC),
        mode="latest_as_of",
    )
    assert after[0].revenue == Decimal("26052")
    assert after[0].adsh == "0001-12-000002"

    # first_filed after amendment -> keeps 26712, adds missing OperatingIncomeLoss,
    # and advances row-level accepted_at to 2012-08-09 so no clock leak occurs.
    first = deduplicate_pit_rows(
        jpm_rows,
        as_of=datetime(2012, 9, 1, 0, 0, tzinfo=UTC),
        mode="first_filed",
    )
    assert first[0].revenue == Decimal("26712")
    assert first[0].provenance["revenue"].adsh == "0001-12-000001"
    assert first[0].operating_income == Decimal("5000")
    assert first[0].accepted_at == datetime(2012, 8, 9, 20, 30, tzinfo=UTC)

    # decision_session strict `<` blocks same-day filed_date (2026-02-04).
    amd_rows = [r for r in res.rows if r.cik == "0000002488"]
    assert deduplicate_pit_rows(amd_rows, decision_session=date(2026, 2, 4)) == ()
    amd_pit = deduplicate_pit_rows(amd_rows, decision_session=date(2027, 3, 1))
    assert amd_pit[0].revenue == Decimal("34639")


def test_q4_derivation_53_week_rounding_and_amendment_q4(tmp_path: Path) -> None:
    # Zip 1: Q1..Q3 for NVDA (Jan FYE) and MU (Aug FYE, 53-week FY26) + NVDA FY27 +/-1M rounding.
    z1 = _write_fsds_zip(
        tmp_path / "part1.zip",
        sub_rows=[
            # NVDA FY26 Q1..Q3
            _sub_row(
                "nv-q1",
                "1045810",
                fye="0131",
                form="10-Q",
                period="20250430",
                fy="2026",
                fp="Q1",
                filed="20250528",
                accepted="2025-05-28 16:00:00.0",
            ),
            _sub_row(
                "nv-q2",
                "1045810",
                fye="0131",
                form="10-Q",
                period="20250731",
                fy="2026",
                fp="Q2",
                filed="20250827",
                accepted="2025-08-27 16:00:00.0",
            ),
            _sub_row(
                "nv-q3",
                "1045810",
                fye="0131",
                form="10-Q",
                period="20251031",
                fy="2026",
                fp="Q3",
                filed="20251119",
                accepted="2025-11-19 16:00:00.0",
            ),
            # MU FY26 Q3 (53-week year ends 2026-09-03 rounded to 20260831)
            _sub_row(
                "mu-q3",
                "723125",
                fye="0831",
                form="10-Q",
                period="20260531",
                fy="2026",
                fp="Q3",
                filed="20260625",
                accepted="2026-06-25 16:00:00.0",
            ),
            # NVDA FY27 Q1 + Q2 rounding check (-$1M diff)
            _sub_row(
                "nv27-q1",
                "1045810",
                fye="0131",
                form="10-Q",
                period="20260430",
                fy="2027",
                fp="Q1",
                filed="20260527",
                accepted="2026-05-27 16:00:00.0",
            ),
            _sub_row(
                "nv27-q2",
                "1045810",
                fye="0131",
                form="10-Q",
                period="20260731",
                fy="2027",
                fp="Q2",
                filed="20260826",
                accepted="2026-08-26 16:00:00.0",
            ),
        ],
        tag_rows=_std_tags(),
        num_rows=[
            ("nv-q1", "Revenues", "us-gaap/2025", "20250430", "1", "USD", "", "", "44062000000"),
            (
                "nv-q1",
                "EarningsPerShareDiluted",
                "us-gaap/2025",
                "20250430",
                "1",
                "USD",
                "",
                "",
                "0.80",
            ),
            # Only Q2_YTD for NVDA Q2 (derives Q2 = 90805 - 44062 = 46743)
            ("nv-q2", "Revenues", "us-gaap/2025", "20250731", "2", "USD", "", "", "90805000000"),
            (
                "nv-q2",
                "EarningsPerShareDiluted",
                "us-gaap/2025",
                "20250731",
                "2",
                "USD",
                "",
                "",
                "1.65",
            ),
            ("nv-q3", "Revenues", "us-gaap/2025", "20251031", "3", "USD", "", "", "147811000000"),
            (
                "nv-q3",
                "EarningsPerShareDiluted",
                "us-gaap/2025",
                "20251031",
                "3",
                "USD",
                "",
                "",
                "2.95",
            ),
            (
                "mu-q3",
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "us-gaap/2025",
                "20260531",
                "3",
                "USD",
                "",
                "",
                "78959000000",
            ),
            ("nv27-q1", "Revenues", "us-gaap/2025", "20260430", "1", "USD", "", "", "81615000000"),
            ("nv27-q2", "Revenues", "us-gaap/2025", "20260731", "1", "USD", "", "", "96221000000"),
            ("nv27-q2", "Revenues", "us-gaap/2025", "20260731", "2", "USD", "", "", "177837000000"),
        ],
    )
    # Zip 2: 10-Ks + 10-K/A + standalone FY missing Q3_YTD.
    z2 = _write_fsds_zip(
        tmp_path / "part2.zip",
        sub_rows=[
            _sub_row(
                "nv-fy",
                "1045810",
                fye="0131",
                form="10-K",
                period="20260131",
                fy="2026",
                fp="FY",
                filed="20260225",
                accepted="2026-02-25 16:42:00.0",
            ),
            _sub_row(
                "nv-fya",
                "1045810",
                fye="0131",
                form="10-K/A",
                period="20260131",
                fy="2026",
                fp="FY",
                filed="20260410",
                accepted="2026-04-10 16:00:00.0",
            ),
            _sub_row(
                "mu-fy",
                "723125",
                fye="0831",
                form="10-K",
                period="20260831",
                fy="2026",
                fp="FY",
                filed="20261009",
                accepted="2026-10-09 16:00:00.0",
            ),
            _sub_row(
                "orphan-fy",
                "999001",
                fye="1231",
                form="10-K",
                period="20251231",
                fy="2025",
                fp="FY",
                filed="20260220",
                accepted="2026-02-20 16:00:00.0",
            ),
        ],
        tag_rows=_std_tags(),
        num_rows=[
            ("nv-fy", "Revenues", "us-gaap/2025", "20260131", "4", "USD", "", "", "215938000000"),
            (
                "nv-fy",
                "EarningsPerShareDiluted",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "",
                "",
                "4.90",
            ),
            ("nv-fya", "Revenues", "us-gaap/2025", "20260131", "4", "USD", "", "", "216000000000"),
            (
                "mu-fy",
                "RevenueFromContractWithCustomerExcludingAssessedTax",
                "us-gaap/2025",
                "20260831",
                "4",
                "USD",
                "",
                "",
                "133188000000",
            ),
            ("orphan-fy", "Revenues", "us-gaap/2025", "20251231", "4", "USD", "", "", "5000000000"),
        ],
    )
    res = parse_fsds_zips([z1, z2])

    # Derived Q2 (from Q2_YTD - Q1) must NEVER derive EPS by subtraction.
    nv_q2 = next(
        r
        for r in res.rows
        if r.cik == "0001045810" and r.ddate == date(2025, 7, 31) and r.qtrs == 1
    )
    assert nv_q2.revenue == Decimal("46743000000")
    assert nv_q2.eps_diluted is None
    assert nv_q2.is_derived_quarter is True

    # Derived Q3 = 147811 - 90805 = 57006.
    nv_q3 = next(
        r
        for r in res.rows
        if r.cik == "0001045810" and r.ddate == date(2025, 10, 31) and r.qtrs == 1
    )
    assert nv_q3.revenue == Decimal("57006000000")

    # Derived Q4 for original 10-K AND amended 10-K/A both exist at their own accepted_at.
    nv_q4s = sorted(
        (
            r
            for r in res.rows
            if r.cik == "0001045810" and r.ddate == date(2026, 1, 31) and r.qtrs == 1
        ),
        key=lambda r: r.accepted_at,
    )
    assert len(nv_q4s) == 2
    assert nv_q4s[0].revenue == Decimal("68127000000")
    assert nv_q4s[0].filed_date == date(2026, 2, 25)
    assert nv_q4s[0].is_derived_q4 is True
    assert nv_q4s[0].eps_diluted is None
    assert set(nv_q4s[0].provenance["revenue"].component_adshs) == {"nv-fy", "nv-q3"}
    assert nv_q4s[1].revenue == Decimal("68189000000")
    assert nv_q4s[1].filed_date == date(2026, 4, 10)

    # MU 53-week FY26 Q4 = 133188 - 78959 = 54229, filed 2026-10-09.
    mu_q4 = next(
        r
        for r in res.rows
        if r.cik == "0000723125" and r.ddate == date(2026, 8, 31) and r.qtrs == 1
    )
    assert mu_q4.revenue == Decimal("54229000000")
    assert mu_q4.filed_date == date(2026, 10, 9)

    # NVDA FY27 -$1M rounding diff accepted with explicit flag.
    nv27_ytd = next(r for r in res.rows if r.adsh == "nv27-q2" and r.qtrs == 2)
    assert "ROUNDING_DIFF_WITHIN_1M" in nv27_ytd.reasons

    # Missing Q3_YTD fails closed (no Q4 row created, rejection counted).
    assert not any(r.cik == "0000999001" and r.qtrs == 1 for r in res.rows)
    assert res.rejections["missing_q3_ytd_for_q4"] == 1


def test_cik_alias_bridge_and_duplicate_archive_handling(tmp_path: Path) -> None:
    z1 = _write_fsds_zip(
        tmp_path / "z1.zip",
        sub_rows=[
            _sub_row(
                "syy-1",
                "96021",
                sic="5141",
                fye="0630",
                period="20260630",
                fy="2026",
                fp="FY",
                filed="20260821",
                accepted="2026-08-21 16:00:00.0",
            )
        ],
        tag_rows=_std_tags(),
        num_rows=[("syy-1", "Revenues", "us-gaap/2025", "20260630", "4", "USD", "", "", "80000")],
    )
    res = parse_fsds_zips([z1, z1], cik_aliases={"0000096021": "0002134688"})
    assert len(res.rows) == 1
    assert res.rows[0].cik == "0002134688"
    assert res.rows[0].source_cik == "0000096021"
    assert any("duplicate identical period skipped" in w for w in res.warnings)

    z2 = _write_fsds_zip(
        tmp_path / "z2.zip",
        sub_rows=[
            _sub_row(
                "syy-1",
                "96021",
                sic="5141",
                fye="0630",
                period="20260630",
                fy="2026",
                fp="FY",
                filed="20260821",
                accepted="2026-08-21 16:00:00.0",
            )
        ],
        tag_rows=_std_tags(),
        num_rows=[("syy-1", "Revenues", "us-gaap/2025", "20260630", "4", "USD", "", "", "99999")],
    )
    with pytest.raises(SecEdgarError, match="conflicting duplicate filing"):
        parse_fsds_zips([z1, z2], cik_aliases={"0000096021": "0002134688"})


def test_ttm_cbop_opa_fallback_ev_splits_and_dataframe(tmp_path: Path) -> None:
    zpath = _write_fsds_zip(
        tmp_path / "v2.zip",
        sub_rows=[
            _sub_row(
                "ac-fy",
                "1045810",
                fye="1231",
                form="10-K",
                period="20251231",
                fy="2025",
                fp="FY",
                filed="20260220",
                accepted="2026-02-20 16:00:00.0",
            ),
            _sub_row(
                "fb-fy",
                "2000002",
                fye="1231",
                form="10-K",
                period="20251231",
                fy="2025",
                fp="FY",
                filed="20260220",
                accepted="2026-02-20 16:00:00.0",
            ),
        ],
        tag_rows=_std_tags(),
        num_rows=[
            # Full CbOP company: GP=1000, SGA=300 (S&M 180 + G&A 120), R&D=100,
            # WC accruals = (AR +60 + Inv +40) - (AP +20 + Accrued +30) = +50
            # CbOP = (1000 - 300 + 100 - 50) / 2000 = 750 / 2000 = 0.375
            # OP/A = (700 + 100) / 2000 = 0.4
            ("ac-fy", "Revenues", "us-gaap/2025", "20251231", "4", "USD", "", "", "1500"),
            ("ac-fy", "CostOfRevenue", "us-gaap/2025", "20251231", "4", "USD", "", "", "500"),
            (
                "ac-fy",
                "SellingAndMarketingExpense",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "180",
            ),
            (
                "ac-fy",
                "GeneralAndAdministrativeExpense",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "120",
            ),
            (
                "ac-fy",
                "ResearchAndDevelopmentExpense",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "100",
            ),
            ("ac-fy", "OperatingIncomeLoss", "us-gaap/2025", "20251231", "4", "USD", "", "", "700"),
            (
                "ac-fy",
                "EarningsPerShareDiluted",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "10.00",
            ),
            (
                "ac-fy",
                "IncreaseDecreaseInAccountsReceivable",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "60",
            ),
            (
                "ac-fy",
                "IncreaseDecreaseInInventories",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "40",
            ),
            (
                "ac-fy",
                "IncreaseDecreaseInAccountsPayable",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "20",
            ),
            (
                "ac-fy",
                "IncreaseDecreaseInAccruedLiabilities",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "30",
            ),
            ("ac-fy", "Assets", "us-gaap/2025", "20251231", "0", "USD", "", "", "2000"),
            (
                "ac-fy",
                "CashAndCashEquivalentsAtCarryingValue",
                "us-gaap/2025",
                "20251231",
                "0",
                "USD",
                "",
                "",
                "300",
            ),
            (
                "ac-fy",
                "ShortTermInvestments",
                "us-gaap/2025",
                "20251231",
                "0",
                "USD",
                "",
                "",
                "200",
            ),
            ("ac-fy", "DebtCurrent", "us-gaap/2025", "20251231", "0", "USD", "", "", "100"),
            (
                "ac-fy",
                "LongTermDebtNoncurrent",
                "us-gaap/2025",
                "20251231",
                "0",
                "USD",
                "",
                "",
                "400",
            ),
            ("ac-fy", "LongTermDebt", "us-gaap/2025", "20251231", "0", "USD", "", "", "450"),
            (
                "ac-fy",
                "CommonStockSharesOutstanding",
                "us-gaap/2025",
                "20251231",
                "0",
                "shares",
                "",
                "",
                "10",
            ),
            # Fallback company: no WC accrual lines, no R&D -> OP/A fallback = 500 / 1000 = 0.5.
            ("fb-fy", "Revenues", "us-gaap/2025", "20251231", "4", "USD", "", "", "1000"),
            ("fb-fy", "OperatingIncomeLoss", "us-gaap/2025", "20251231", "4", "USD", "", "", "500"),
            ("fb-fy", "Assets", "us-gaap/2025", "20251231", "0", "USD", "", "", "1000"),
            (
                "fb-fy",
                "CashAndCashEquivalentsAtCarryingValue",
                "us-gaap/2025",
                "20251231",
                "0",
                "USD",
                "",
                "",
                "100",
            ),
        ],
    )
    res = parse_fsds_zip(zpath)
    df = res.to_dataframe()
    assert list(df.columns[:3]) == ["cik", "fiscal_period", "accepted_at"]
    assert pd.api.types.is_datetime64_any_dtype(df["accepted_at"])
    assert str(df["accepted_at"].dt.tz) == "UTC"
    assert "tag_revenue" in df.columns
    assert "adsh_revenue" in df.columns

    split = SplitEvent(
        symbol="NVDA",
        effective_session=date(2026, 3, 15),
        new_shares=10,
        old_shares=1,
        known_at=datetime(2026, 3, 1, 12, 0, tzinfo=UTC),
    )
    as_of = datetime(2026, 3, 31, 21, 0, tzinfo=UTC)
    snap = build_ttm_snapshot(
        res.rows,
        cik="1045810",
        as_of=as_of,
        decision_session=date(2026, 3, 31),
        split_events=[split],
        share_basis_symbol="NVDA",
    )
    assert snap.ttm_wc_accruals == Decimal("50")
    assert snap.cbop == Decimal("0.375")
    assert snap.op_a_fallback == Decimal("0.4")
    assert snap.quality_basis == "cbop"
    assert snap.total_debt == Decimal(
        "500"
    )  # DebtCurrent + LongTermDebtNoncurrent (no double count!)
    assert snap.ev_cash == Decimal("500")  # Cash + STI
    assert snap.shares_outstanding_raw == Decimal("10")
    assert snap.shares_outstanding_adjusted == Decimal("100")
    assert snap.eps_diluted == Decimal("10.00")
    assert snap.eps_diluted_adjusted == Decimal("1.00")
    assert not snap.stale

    # EV = 25 * 100 + 500 - 500 = 2500
    ev, ev_reasons = compute_enterprise_value(
        raw_close=25.0,
        shares_outstanding=snap.shares_outstanding_adjusted,
        total_debt=snap.total_debt,
        ev_cash=snap.ev_cash,
    )
    assert ev == Decimal("2500")
    assert ev_reasons == ()

    # Wire directly into factor_ranker_v2.CandidateRow to verify interface compatibility.
    candidate = CandidateRow(
        symbol="NVDA",
        issuer_id=snap.cik,
        sector_group="36",
        is_us_gaap_10q=True,
        excluded_sic_or_ma=snap.is_financial_sic,
        raw_close=25.0,
        median_dollar_vol_60d=100_000_000.0,
        history_bars=300,
        latest_filed_date=snap.latest_filed_date,
        cbop=float(snap.cbop) if snap.cbop is not None else None,
        op_a_fallback=float(snap.op_a_fallback) if snap.op_a_fallback is not None else None,
        ebit_ev=float(snap.ttm_operating_income / ev)
        if snap.ttm_operating_income is not None and ev is not None
        else None,
        mom_12_7=0.2,
        ev=float(ev) if ev is not None else None,
        assets=float(snap.assets) if snap.assets is not None else None,
    )
    assert candidate.cbop == pytest.approx(0.375)
    assert candidate.ebit_ev == pytest.approx(700.0 / 2500.0)

    # OP/A fallback company fails closed on debt/shares/EV.
    fb = build_ttm_snapshot(res.rows, cik="2000002", as_of=as_of)
    assert fb.cbop is None
    assert fb.quality_basis == "op_a_fallback"
    assert fb.op_a_fallback == Decimal("0.5")
    assert "QUALITY_FALLBACK_OPA" in fb.reasons
    assert "RD_NOT_REPORTED_ZERO_ADDBACK" in fb.reasons
    assert "EV_CASH_EXCLUDES_STI" in fb.reasons
    assert "NO_DEBT_REPORTED" in fb.reasons
    assert "NO_PIT_SHARES_IN_FSDS" in fb.reasons
    ev_none, ev_errs = compute_enterprise_value(
        raw_close=10.0,
        shares_outstanding=fb.shares_outstanding_adjusted,
        total_debt=fb.total_debt,
        ev_cash=fb.ev_cash,
    )
    assert ev_none is None
    assert set(ev_errs) == {"MISSING_SHARES_FOR_EV", "MISSING_TOTAL_DEBT_FOR_EV"}


def test_split_helpers_and_pre_filter_and_bad_archives(tmp_path: Path) -> None:
    split = SplitEvent(
        symbol="NVDA",
        effective_session=date(2024, 6, 10),
        new_shares=10,
        old_shares=1,
        known_at=datetime(2024, 5, 22, 21, 0, tzinfo=UTC),
    )
    assert adjust_shares_for_splits(
        Decimal("2464"),
        share_basis_date=date(2024, 1, 31),
        as_of=date(2024, 6, 28),
        known_at=datetime(2024, 6, 28, 21, 0, tzinfo=UTC),
        events=[split],
        symbol="NVDA",
    ) == Decimal("24640")
    assert adjust_per_share_for_splits(
        Decimal("12.50"),
        period_end=date(2024, 1, 31),
        as_of=date(2024, 6, 28),
        known_at=datetime(2024, 6, 28, 21, 0, tzinfo=UTC),
        events=[split],
        symbol="NVDA",
    ) == Decimal("1.25")
    # Future unknown split must fail closed.
    with pytest.raises(SecEdgarError, match="not known by"):
        adjust_shares_for_splits(
            Decimal("2464"),
            share_basis_date=date(2024, 1, 31),
            as_of=date(2024, 6, 28),
            known_at=datetime(2024, 5, 1, 0, 0, tzinfo=UTC),
            events=[split],
        )

    # pre.txt filtering keeps BS/IS primary + parenthetical shares, drops footnote/UN.
    zpre = _write_fsds_zip(
        tmp_path / "pre.zip",
        sub_rows=[_sub_row("p1", "1045810", period="20260131")],
        tag_rows=_std_tags(),
        num_rows=[
            ("p1", "Revenues", "us-gaap/2025", "20260131", "4", "USD", "", "", "100"),
            ("p1", "InventoryNet", "us-gaap/2025", "20260131", "0", "USD", "", "", "50"),
            (
                "p1",
                "CommonStockSharesOutstanding",
                "us-gaap/2025",
                "20260131",
                "0",
                "shares",
                "",
                "",
                "20",
            ),
        ],
        pre_rows=[
            ("p1", "IS", "0", "Revenues", "us-gaap/2025"),
            ("p1", "UN", "0", "InventoryNet", "us-gaap/2025"),
            ("p1", "BS", "1", "CommonStockSharesOutstanding", "us-gaap/2025"),
        ],
    )
    res_pre = parse_fsds_zip(zpre, require_primary_statements=True)
    assert res_pre.rejections["excluded_non_primary_stmt"] == 1
    assert any(r.common_stock_shares_outstanding == Decimal("20") for r in res_pre.rows)
    assert all(r.inventory_net is None for r in res_pre.rows)

    # Missing pre.txt with require_primary_statements=True fails closed.
    znopre = _write_fsds_zip(
        tmp_path / "nopre.zip",
        sub_rows=[_sub_row("p1", "1045810")],
        tag_rows=_std_tags(),
        num_rows=[("p1", "Revenues", "us-gaap/2025", "20260131", "4", "USD", "", "", "100")],
    )
    with pytest.raises(SecEdgarError, match=r"pre\.txt missing"):
        parse_fsds_zip(znopre, require_primary_statements=True)

    # Unexpected crdr rejected to prevent silent sign flip.
    zbad_crdr = _write_fsds_zip(
        tmp_path / "crdr.zip",
        sub_rows=[_sub_row("p1", "1045810")],
        tag_rows=[("IncreaseDecreaseInAccountsReceivable", "us-gaap/2025", "0", "D", "D")],
        num_rows=[
            (
                "p1",
                "IncreaseDecreaseInAccountsReceivable",
                "us-gaap/2025",
                "20260131",
                "4",
                "USD",
                "",
                "",
                "100",
            )
        ],
    )
    res_crdr = parse_fsds_zip(zbad_crdr)
    assert res_crdr.rejections["unexpected_crdr"] == 1
    assert res_crdr.rows == ()

    # Corrupt zip, missing file, missing member, traversal, non-finite value, dup PK.
    bad_zip = tmp_path / "corrupt.zip"
    bad_zip.write_bytes(b"not a zip")
    with pytest.raises(SecEdgarError, match="corrupt or unreadable"):
        parse_fsds_zip(bad_zip)
    with pytest.raises(SecEdgarError, match="not found"):
        parse_fsds_zip(tmp_path / "missing.zip")
    with pytest.raises(SecEdgarError, match="at least one"):
        parse_fsds_zips([])

    zmissing = _write_fsds_zip(
        tmp_path / "nonum.zip",
        sub_rows=[],
        tag_rows=[],
        num_rows=[],
        include_members=("sub.txt", "tag.txt"),
    )
    with pytest.raises(SecEdgarError, match="missing required FSDS files"):
        parse_fsds_zip(zmissing)

    ztrav = _write_fsds_zip(
        tmp_path / "trav.zip",
        sub_rows=[],
        tag_rows=[],
        num_rows=[],
        extra_members={"../evil.txt": "x"},
    )
    with pytest.raises(SecEdgarError, match="unsafe archive member path"):
        parse_fsds_zip(ztrav)

    znan = _write_fsds_zip(
        tmp_path / "nan.zip",
        sub_rows=[_sub_row("p1")],
        tag_rows=_std_tags(),
        num_rows=[("p1", "Revenues", "us-gaap/2025", "20260131", "4", "USD", "", "", "NaN")],
    )
    with pytest.raises(SecEdgarError, match="non-finite"):
        parse_fsds_zip(znan)

    zdup = _write_fsds_zip(
        tmp_path / "dup.zip",
        sub_rows=[_sub_row("p1")],
        tag_rows=_std_tags(),
        num_rows=[
            ("p1", "Revenues", "us-gaap/2025", "20260131", "4", "USD", "", "", "100"),
            ("p1", "Revenues", "us-gaap/2025", "20260131", "4", "USD", "", "", "100"),
        ],
    )
    with pytest.raises(SecEdgarError, match="duplicate primary key"):
        parse_fsds_zip(zdup)

    zbadcol = _write_fsds_zip(
        tmp_path / "badcol.zip",
        sub_rows=[],
        tag_rows=[],
        num_rows=[],
        sub_header=("adsh", "cik"),
    )
    with pytest.raises(SecEdgarError, match="missing required columns"):
        parse_fsds_zip(zbadcol)

    # Empty parse result DataFrame keeps schema and UTC dtype.
    zempty = _write_fsds_zip(tmp_path / "empty.zip", sub_rows=[], tag_rows=[], num_rows=[])
    empty_df = parse_fsds_zip(zempty).to_dataframe()
    assert empty_df.empty
    assert str(empty_df["accepted_at"].dt.tz) == "UTC"


def test_ev_fail_closed_and_non_consecutive_ttm() -> None:
    assert compute_enterprise_value(
        raw_close=0.0,
        shares_outstanding=Decimal("10"),
        total_debt=Decimal("0"),
        ev_cash=Decimal("0"),
    ) == (None, ("NON_POSITIVE_RAW_CLOSE",))
    assert compute_enterprise_value(
        raw_close=5.0,
        shares_outstanding=Decimal("10"),
        total_debt=Decimal("0"),
        ev_cash=Decimal("100"),
    ) == (None, ("NON_POSITIVE_EV",))

    def _q_rec(ddate: date, adsh: str) -> FilingPeriodRecord:
        acc = datetime(ddate.year, ddate.month, 28, 21, 0, tzinfo=UTC)
        return FilingPeriodRecord(
            cik="0001045810",
            source_cik="0001045810",
            fiscal_period=f"{ddate.isoformat()}:qtrs1",
            ddate=ddate,
            qtrs=1,
            period_label="Q1",
            accepted_at=acc,
            filed_date=acc.date(),
            adsh=adsh,
            form="10-Q",
            sic=3674,
            fye="1231",
            afs="1-LAF",
            fiscal_year=ddate.year,
            fiscal_period_focus="Q1",
            prevrpt=False,
            is_financial_sic=False,
            revenue=Decimal("100"),
            provenance={
                "revenue": FieldProvenance("revenue", "Revenues", adsh, acc.date(), acc, "USD")
            },
        )

    # Gap between Q2 and Q4 -> NON_CONSECUTIVE_TTM_QUARTERS.
    gapped = [
        _q_rec(date(2025, 3, 31), "q1"),
        _q_rec(date(2025, 6, 30), "q2"),
        _q_rec(date(2026, 3, 31), "q3"),
        _q_rec(date(2026, 6, 30), "q4"),
    ]
    snap = build_ttm_snapshot(
        gapped,
        cik="1045810",
        as_of=datetime(2026, 7, 15, 0, 0, tzinfo=UTC),
    )
    assert "NON_CONSECUTIVE_TTM_QUARTERS" in snap.reasons
    assert snap.ttm_revenue is None


def test_four_quarter_ttm_cbop_partial_rd_and_debt_variants(tmp_path: Path) -> None:
    zpath = _write_fsds_zip(
        tmp_path / "ttm4.zip",
        sub_rows=[
            _sub_row(
                "q1",
                "1045810",
                fye="1231",
                form="10-Q",
                period="20250331",
                fy="2025",
                fp="Q1",
                filed="20250501",
                accepted="2025-05-01 16:00:00.0",
            ),
            _sub_row(
                "q2",
                "1045810",
                fye="1231",
                form="10-Q",
                period="20250630",
                fy="2025",
                fp="Q2",
                filed="20250801",
                accepted="2025-08-01 16:00:00.0",
            ),
            _sub_row(
                "q3",
                "1045810",
                fye="1231",
                form="10-Q",
                period="20250930",
                fy="2025",
                fp="Q3",
                filed="20251101",
                accepted="2025-11-01 16:00:00.0",
            ),
            _sub_row(
                "fy",
                "1045810",
                fye="1231",
                form="10-K",
                period="20251231",
                fy="2025",
                fp="FY",
                filed="20260220",
                accepted="2026-02-20 16:00:00.0",
            ),
            _sub_row(
                "q1-26",
                "1045810",
                fye="1231",
                form="10-Q",
                period="20260331",
                fy="2026",
                fp="Q1",
                filed="20260501",
                accepted="2026-05-01 16:00:00.0",
            ),
            # Separate CIK for debt variants + GrossProfit mismatch.
            _sub_row("d1", "3000001", fye="1231", form="10-K", period="20251231", fy="2025"),
            _sub_row("d2", "3000002", fye="1231", form="10-K", period="20251231", fy="2025"),
            _sub_row("d3", "3000003", fye="1231", form="10-K", period="20251231", fy="2025"),
            _sub_row("d4", "3000004", fye="1231", form="10-K", period="20251231", fy="2025"),
            _sub_row("d5", "3000005", fye="1231", form="10-K", period="20251231", fy="2025"),
        ],
        tag_rows=_std_tags(),
        num_rows=[
            # Q1..Q3 standalone + FY (missing Q3_YTD -> uses Q4 = FY - (Q1+Q2+Q3) fallback).
            ("q1", "Revenues", "us-gaap/2025", "20250331", "1", "USD", "", "", "100"),
            ("q1", "GrossProfit", "us-gaap/2025", "20250331", "1", "USD", "", "", "60"),
            (
                "q1",
                "SellingGeneralAndAdministrativeExpense",
                "us-gaap/2025",
                "20250331",
                "1",
                "USD",
                "",
                "",
                "20",
            ),
            (
                "q1",
                "ResearchAndDevelopmentExpense",
                "us-gaap/2025",
                "20250331",
                "1",
                "USD",
                "",
                "",
                "10",
            ),
            ("q1", "OperatingIncomeLoss", "us-gaap/2025", "20250331", "1", "USD", "", "", "30"),
            (
                "q1",
                "IncreaseDecreaseInAccountsReceivable",
                "us-gaap/2025",
                "20250331",
                "1",
                "USD",
                "",
                "",
                "5",
            ),
            (
                "q1",
                "IncreaseDecreaseInAccountsPayable",
                "us-gaap/2025",
                "20250331",
                "1",
                "USD",
                "",
                "",
                "2",
            ),
            ("q2", "Revenues", "us-gaap/2025", "20250630", "1", "USD", "", "", "110"),
            ("q2", "GrossProfit", "us-gaap/2025", "20250630", "1", "USD", "", "", "65"),
            (
                "q2",
                "SellingGeneralAndAdministrativeExpense",
                "us-gaap/2025",
                "20250630",
                "1",
                "USD",
                "",
                "",
                "20",
            ),
            (
                "q2",
                "ResearchAndDevelopmentExpense",
                "us-gaap/2025",
                "20250630",
                "1",
                "USD",
                "",
                "",
                "10",
            ),
            ("q2", "OperatingIncomeLoss", "us-gaap/2025", "20250630", "1", "USD", "", "", "35"),
            (
                "q2",
                "IncreaseDecreaseInAccountsReceivable",
                "us-gaap/2025",
                "20250630",
                "1",
                "USD",
                "",
                "",
                "5",
            ),
            (
                "q2",
                "IncreaseDecreaseInAccountsPayable",
                "us-gaap/2025",
                "20250630",
                "1",
                "USD",
                "",
                "",
                "2",
            ),
            ("q3", "Revenues", "us-gaap/2025", "20250930", "1", "USD", "", "", "120"),
            ("q3", "GrossProfit", "us-gaap/2025", "20250930", "1", "USD", "", "", "70"),
            (
                "q3",
                "SellingGeneralAndAdministrativeExpense",
                "us-gaap/2025",
                "20250930",
                "1",
                "USD",
                "",
                "",
                "20",
            ),
            (
                "q3",
                "ResearchAndDevelopmentExpense",
                "us-gaap/2025",
                "20250930",
                "1",
                "USD",
                "",
                "",
                "10",
            ),
            ("q3", "OperatingIncomeLoss", "us-gaap/2025", "20250930", "1", "USD", "", "", "40"),
            (
                "q3",
                "IncreaseDecreaseInAccountsReceivable",
                "us-gaap/2025",
                "20250930",
                "1",
                "USD",
                "",
                "",
                "5",
            ),
            (
                "q3",
                "IncreaseDecreaseInAccountsPayable",
                "us-gaap/2025",
                "20250930",
                "1",
                "USD",
                "",
                "",
                "2",
            ),
            # Q3_YTD intentionally omitted for FY -> exercises FY - (Q1+Q2+Q3) fallback!
            ("fy", "Revenues", "us-gaap/2025", "20251231", "4", "USD", "", "", "460"),
            ("fy", "GrossProfit", "us-gaap/2025", "20251231", "4", "USD", "", "", "270"),
            (
                "fy",
                "SellingGeneralAndAdministrativeExpense",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "80",
            ),
            (
                "fy",
                "ResearchAndDevelopmentExpense",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "40",
            ),
            ("fy", "OperatingIncomeLoss", "us-gaap/2025", "20251231", "4", "USD", "", "", "150"),
            (
                "fy",
                "IncreaseDecreaseInAccountsReceivable",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "20",
            ),
            (
                "fy",
                "IncreaseDecreaseInAccountsPayable",
                "us-gaap/2025",
                "20251231",
                "4",
                "USD",
                "",
                "",
                "8",
            ),
            # Q1 2026 omits R&D -> triggers PARTIAL_TTM_RD_EXPENSE fail-closed on Q1 2026 TTM.
            ("q1-26", "Revenues", "us-gaap/2025", "20260331", "1", "USD", "", "", "140"),
            ("q1-26", "GrossProfit", "us-gaap/2025", "20260331", "1", "USD", "", "", "80"),
            (
                "q1-26",
                "SellingGeneralAndAdministrativeExpense",
                "us-gaap/2025",
                "20260331",
                "1",
                "USD",
                "",
                "",
                "20",
            ),
            ("q1-26", "OperatingIncomeLoss", "us-gaap/2025", "20260331", "1", "USD", "", "", "50"),
            (
                "q1-26",
                "IncreaseDecreaseInAccountsReceivable",
                "us-gaap/2025",
                "20260331",
                "1",
                "USD",
                "",
                "",
                "5",
            ),
            (
                "q1-26",
                "IncreaseDecreaseInAccountsPayable",
                "us-gaap/2025",
                "20260331",
                "1",
                "USD",
                "",
                "",
                "2",
            ),
            ("q1-26", "Assets", "us-gaap/2025", "20260331", "0", "USD", "", "", "1000"),
            (
                "q1-26",
                "WeightedAverageNumberOfDilutedSharesOutstanding",
                "us-gaap/2025",
                "20260331",
                "1",
                "shares",
                "",
                "",
                "50",
            ),
            # Debt variants + GP mismatch
            ("d1", "LongTermDebtNoncurrent", "us-gaap/2025", "20251231", "0", "USD", "", "", "400"),
            ("d1", "LongTermDebtCurrent", "us-gaap/2025", "20251231", "0", "USD", "", "", "50"),
            ("d1", "ShortTermBorrowings", "us-gaap/2025", "20251231", "0", "USD", "", "", "25"),
            ("d2", "LongTermDebtNoncurrent", "us-gaap/2025", "20251231", "0", "USD", "", "", "300"),
            ("d3", "LongTermDebt", "us-gaap/2025", "20251231", "0", "USD", "", "", "600"),
            ("d4", "LongTermDebt", "us-gaap/2025", "20251231", "0", "USD", "", "", "600"),
            ("d4", "ShortTermBorrowings", "us-gaap/2025", "20251231", "0", "USD", "", "", "40"),
            ("d5", "DebtCurrent", "us-gaap/2025", "20251231", "0", "USD", "", "", "80"),
            ("d5", "Revenues", "us-gaap/2025", "20251231", "4", "USD", "", "", "100000000"),
            ("d5", "CostOfRevenue", "us-gaap/2025", "20251231", "4", "USD", "", "", "40000000"),
            ("d5", "GrossProfit", "us-gaap/2025", "20251231", "4", "USD", "", "", "75000000"),
        ],
    )
    res = parse_fsds_zip(zpath)
    q4 = next(
        r
        for r in res.rows
        if r.cik == "0001045810" and r.ddate == date(2025, 12, 31) and r.qtrs == 1
    )
    assert q4.revenue == Decimal("130")  # 460 - (100 + 110 + 120)
    assert q4.is_derived_q4 is True

    # Q1 2026 TTM uses 4 consecutive standalone quarters (Q2..Q4 2025 + Q1 2026),
    # fails closed on partial R&D, and keeps wtd-avg shares separate unless explicitly opted in.
    snap = build_ttm_snapshot(
        res.rows,
        cik="1045810",
        as_of=datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
    )
    assert snap.ttm_revenue == Decimal("500")
    assert snap.ttm_wc_accruals == Decimal("12")  # (5+5+5+5) - (2+2+2+2)
    assert "PARTIAL_TTM_RD_EXPENSE" in snap.reasons
    assert snap.cbop is None
    assert snap.quality_value is None
    assert snap.shares_outstanding_raw is None
    assert snap.weighted_avg_diluted_shares == Decimal("50")

    snap_dei = build_ttm_snapshot(
        res.rows,
        cik="1045810",
        as_of=datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
        external_dei_shares=Decimal("55"),
    )
    assert snap_dei.shares_basis == "dei_external"
    assert snap_dei.shares_outstanding_adjusted == Decimal("55")

    snap_wtd = build_ttm_snapshot(
        res.rows,
        cik="1045810",
        as_of=datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
        allow_wtd_avg_shares_fallback=True,
    )
    assert snap_wtd.shares_basis == "weighted_avg_diluted_fallback"
    assert snap_wtd.shares_outstanding_adjusted == Decimal("50")

    # Debt variants + GP mismatch
    d1 = next(r for r in res.rows if r.cik == "0003000001")
    d2 = next(r for r in res.rows if r.cik == "0003000002")
    d3 = next(r for r in res.rows if r.cik == "0003000003")
    d4 = next(r for r in res.rows if r.cik == "0003000004")
    d5_bs = next(r for r in res.rows if r.cik == "0003000005" and r.qtrs == 0)
    d5_fy = next(r for r in res.rows if r.cik == "0003000005" and r.qtrs == 4)
    assert d1.total_debt == Decimal("475")
    assert d2.total_debt == Decimal("300")
    assert "MISSING_CURRENT_DEBT_LINE" in d2.reasons
    assert d3.total_debt == Decimal("600")
    assert "MISSING_SHORT_TERM_BORROWINGS" in d3.reasons
    assert d4.total_debt == Decimal("640")
    assert d5_bs.total_debt == Decimal("80")
    assert "NO_LONG_TERM_DEBT" in d5_bs.reasons
    assert "GROSS_PROFIT_MISMATCH" in d5_fy.reasons

    # Stale filing + latest_as_of without cutoff + empty snapshot
    stale_snap = build_ttm_snapshot(
        res.rows,
        cik="1045810",
        as_of=datetime(2027, 1, 1, 0, 0, tzinfo=UTC),
    )
    assert stale_snap.stale is True
    assert "STALE_FILING" in stale_snap.reasons
    empty_snap = build_ttm_snapshot(
        res.rows,
        cik="9999999",
        as_of=datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
    )
    assert empty_snap.reasons == ("NO_FILINGS_AS_OF",)
    with pytest.raises(SecEdgarError, match="requires an explicit"):
        deduplicate_pit_rows(res.rows, mode="latest_as_of")


def test_ytd_mismatch_and_q3_fallback(tmp_path: Path) -> None:
    zpath = _write_fsds_zip(
        tmp_path / "ytd.zip",
        sub_rows=[
            _sub_row(
                "q1",
                "4000001",
                fye="1231",
                form="10-Q",
                period="20250331",
                fp="Q1",
                filed="20250501",
                accepted="2025-05-01 16:00:00.0",
            ),
            _sub_row(
                "q2",
                "4000001",
                fye="1231",
                form="10-Q",
                period="20250630",
                fp="Q2",
                filed="20250801",
                accepted="2025-08-01 16:00:00.0",
            ),
            _sub_row(
                "q3",
                "4000001",
                fye="1231",
                form="10-Q",
                period="20250930",
                fp="Q3",
                filed="20251101",
                accepted="2025-11-01 16:00:00.0",
            ),
        ],
        tag_rows=_std_tags(),
        num_rows=[
            ("q1", "Revenues", "us-gaap/2025", "20250331", "1", "USD", "", "", "100000000"),
            ("q2", "Revenues", "us-gaap/2025", "20250630", "1", "USD", "", "", "110000000"),
            # Deliberately mismatched Q2_YTD (230M vs 210M -> > tolerance).
            ("q2", "Revenues", "us-gaap/2025", "20250630", "2", "USD", "", "", "230000000"),
            # Q3_YTD for another period without Q2_YTD uses Q1+Q2 fallback!
            ("q3", "Revenues", "us-gaap/2025", "20250930", "3", "USD", "", "", "350000000"),
        ],
    )
    res = parse_fsds_zip(zpath)
    q2_ytd = next(r for r in res.rows if r.adsh == "q2" and r.qtrs == 2)
    assert "YTD_RECONCILIATION_MISMATCH" in q2_ytd.reasons

    # Second zip with Q2_YTD omitted checks Q3 = Q3_YTD - (Q1+Q2).
    zfb = _write_fsds_zip(
        tmp_path / "q3fb.zip",
        sub_rows=[
            _sub_row(
                "a1",
                "4000002",
                fye="1231",
                form="10-Q",
                period="20250331",
                fp="Q1",
                filed="20250501",
                accepted="2025-05-01 16:00:00.0",
            ),
            _sub_row(
                "a2",
                "4000002",
                fye="1231",
                form="10-Q",
                period="20250630",
                fp="Q2",
                filed="20250801",
                accepted="2025-08-01 16:00:00.0",
            ),
            _sub_row(
                "a3",
                "4000002",
                fye="1231",
                form="10-Q",
                period="20250930",
                fp="Q3",
                filed="20251101",
                accepted="2025-11-01 16:00:00.0",
            ),
        ],
        tag_rows=_std_tags(),
        num_rows=[
            ("a1", "Revenues", "us-gaap/2025", "20250331", "1", "USD", "", "", "100"),
            ("a2", "Revenues", "us-gaap/2025", "20250630", "1", "USD", "", "", "110"),
            ("a3", "Revenues", "us-gaap/2025", "20250930", "3", "USD", "", "", "340"),
        ],
    )
    res_fb = parse_fsds_zip(zfb)
    q3_der = next(r for r in res_fb.rows if r.adsh == "a3" and r.qtrs == 1)
    assert q3_der.revenue == Decimal("130")
    assert q3_der.is_derived_quarter is True
