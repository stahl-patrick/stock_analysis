from __future__ import annotations

import zipfile
from pathlib import Path

import polars as pl
import pytest

from stock_analysis.sec_filings.download_form345_bulk import (
    form345_zip_url,
    iter_form345_quarters,
)
from stock_analysis.sec_filings.extract_form345_bulk import extract_form345_bulk
from stock_analysis.sec_filings.harmonize_insider_transactions import (
    DATA_SOURCE_BULK,
    DATA_SOURCE_HOT,
    HARMONIZED_INSIDER_SCHEMA,
    harmonize_insider_transactions,
)


def _write_form345_zip(path: Path, files: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return path


def test_iter_form345_quarters_and_url() -> None:
    assert iter_form345_quarters(2023, 2024, 2) == [
        (2023, 1),
        (2023, 2),
        (2023, 3),
        (2023, 4),
        (2024, 1),
        (2024, 2),
    ]
    assert form345_zip_url(2024, 4).endswith("/2024q4_form345.zip")
    with pytest.raises(ValueError, match="2006"):
        iter_form345_quarters(2005, 2006, 1)


def test_extract_form345_bulk_post_2023_joint_owners_and_derivatives(tmp_path: Path) -> None:
    zip_path = _write_form345_zip(
        tmp_path / "2024q4_form345.zip",
        {
            "SUBMISSION.tsv": "\n".join(
                [
                    "ACCESSION_NUMBER\tFILING_DATE\tPERIOD_OF_REPORT\tDOCUMENT_TYPE\tISSUERCIK\tISSUERNAME\tISSUERTRADINGSYMBOL\tAFF10B5ONE",
                    "0001-24-000001\t31-OCT-2024\t29-OCT-2024\t4\t789019\tMICROSOFT CORP\tMSFT\t0",
                    "0001-24-000002\t01-NOV-2024\t30-OCT-2024\t4\t320193\tAPPLE INC\tAAPL\t1",
                    "0001-24-000003\t02-NOV-2024\t30-OCT-2024\t3\t789019\tMICROSOFT CORP\tMSFT\t0",
                ]
            ),
            "REPORTINGOWNER.tsv": "\n".join(
                [
                    "ACCESSION_NUMBER\tRPTOWNERCIK\tRPTOWNERNAME\tRPTOWNER_RELATIONSHIP\tRPTOWNER_TITLE",
                    "0001-24-000001\t1000002\tJoint Co-Filer\tDirector\t",
                    "0001-24-000001\t1000001\tSatya Nadella\tOfficer\tChief Executive Officer",
                    "0001-24-000002\t2000001\tTim Cook\tDirector\t",
                ]
            ),
            "NONDERIV_TRANS.tsv": "\n".join(
                [
                    "ACCESSION_NUMBER\tSECURITY_TITLE\tTRANS_DATE\tTRANS_CODE\tTRANS_SHARES\tTRANS_PRICEPERSHARE",
                    "0001-24-000001\tCommon Stock\t28-OCT-2024\tP\t1000\t420.50",
                    "0001-24-000002\tCommon Stock\t\tS\t500\t225.00",
                    "0001-24-000003\tCommon Stock\t28-OCT-2024\tP\t100\t420.00",
                ]
            ),
            "DERIV_TRANS.tsv": "\n".join(
                [
                    "ACCESSION_NUMBER\tSECURITY_TITLE\tTRANS_DATE\tTRANS_CODE\tTRANS_SHARES\tTRANS_PRICEPERSHARE\tTRANS_TOTAL_VALUE",
                    "0001-24-000001\tStock Option\t29-OCT-2024\tM\t200\t\t15000",
                ]
            ),
        },
    )

    df = extract_form345_bulk(zip_path)
    assert df.schema == HARMONIZED_INSIDER_SCHEMA
    # Form 3 excluded; joint reporting owners must not duplicate transactions.
    assert df.height == 3

    msft_buy = df.filter((pl.col("accession_number") == "0001-24-000001") & (~pl.col("is_derivative"))).to_dicts()[0]
    assert msft_buy["issuer_cik"] == "0000789019"
    assert msft_buy["insider_cik"] == "0001000001"
    assert msft_buy["insider_name"] == "Satya Nadella"
    assert msft_buy["insider_position"] == "Chief Executive Officer"
    assert msft_buy["transaction_code"] == "P"
    assert msft_buy["transaction_type"] == "Purchase"
    assert msft_buy["is_open_market_purchase"] is True
    assert msft_buy["is_10b5_1_plan"] is False
    assert msft_buy["value"] == pytest.approx(420_500.0)
    assert msft_buy["transaction_date"] == "2024-10-28"
    assert msft_buy["filing_date"] == "2024-10-31"
    assert msft_buy["data_source"] == DATA_SOURCE_BULK

    # Missing line TRANS_DATE falls back to PERIOD_OF_REPORT; missing title falls back to relationship.
    aapl_sale = df.filter(pl.col("accession_number") == "0001-24-000002").to_dicts()[0]
    assert aapl_sale["insider_position"] == "Director"
    assert aapl_sale["is_10b5_1_plan"] is True
    assert aapl_sale["transaction_date"] == "2024-10-30"

    # Derivative value falls back to TRANS_TOTAL_VALUE when price_per_share is missing.
    deriv = df.filter(pl.col("is_derivative")).to_dicts()[0]
    assert deriv["value"] == pytest.approx(15_000.0)

    filtered = extract_form345_bulk(zip_path, include_derivatives=False, issuer_ciks={"789019"})
    assert filtered.height == 1
    assert filtered["issuer_cik"].to_list() == ["0000789019"]


def test_extract_form345_bulk_pre_2023_without_aff10b5one(tmp_path: Path) -> None:
    zip_path = _write_form345_zip(
        tmp_path / "2016q1_form345.zip",
        {
            "SUBMISSION.tsv": "\n".join(
                [
                    "ACCESSION_NUMBER\tFILING_DATE\tPERIOD_OF_REPORT\tDOCUMENT_TYPE\tISSUERCIK\tISSUERNAME\tISSUERTRADINGSYMBOL",
                    "0001-16-000001\t15-FEB-2016\t12-FEB-2016\t4\t789019\tMICROSOFT CORP\tMSFT",
                ]
            ),
            "REPORTINGOWNER.tsv": "\n".join(
                [
                    "ACCESSION_NUMBER\tRPTOWNERCIK\tRPTOWNERNAME\tRPTOWNER_RELATIONSHIP\tRPTOWNER_TITLE",
                    "0001-16-000001\t1000001\tAmy Hood\tOfficer\tCFO",
                ]
            ),
            "NONDERIV_TRANS.tsv": "\n".join(
                [
                    "ACCESSION_NUMBER\tSECURITY_TITLE\tTRANS_DATE\tTRANS_CODE\tTRANS_SHARES\tTRANS_PRICEPERSHARE",
                    "0001-16-000001\tCommon Stock\t12-FEB-2016\tP\t500\t50.00",
                ]
            ),
        },
    )

    df = extract_form345_bulk(zip_path)
    assert df.height == 1
    # Missing pre-2023 AFF10B5ONE column stays None (never silently False).
    assert df["is_10b5_1_plan"][0] is None


def test_harmonize_insider_transactions_reconciles_bulk_and_hot() -> None:
    bulk = pl.DataFrame(
        [
            {
                "issuer_cik": "0000789019",
                "issuer_name": "MICROSOFT CORP",
                "issuer_ticker": "MSFT",
                "insider_cik": "0001000001",
                "insider_name": "Satya Nadella",
                "insider_position": "CEO",
                "transaction_code": "P",
                "transaction_type": "Purchase",
                "is_open_market_purchase": True,
                "is_10b5_1_plan": False,
                "is_derivative": False,
                "security_title": "Common Stock",
                "shares": 1000.0,
                "price_per_share": 400.0,
                "value": 400_000.0,
                "transaction_date": "2024-10-28",
                "filing_date": "2024-10-30",
                "accession_number": "ACC-OVERLAP",
                "form": "4",
                "data_source": DATA_SOURCE_BULK,
            }
        ]
    )
    # Hot-track schema matches extract_insider_transactions (no insider_cik or data_source).
    hot = pl.DataFrame(
        [
            {
                "issuer_cik": "0000789019",
                "issuer_name": "MICROSOFT CORP",
                "issuer_ticker": "MSFT",
                "insider_name": "Satya Nadella",
                "insider_position": "CEO",
                "transaction_code": "P",
                "transaction_type": "Purchase",
                "is_open_market_purchase": True,
                "is_10b5_1_plan": False,
                "is_derivative": False,
                "security_title": "Common Stock",
                "shares": 1000.0,
                "price_per_share": 400.0,
                "value": 400_000.0,
                "transaction_date": "2024-10-29",
                "filing_date": "2024-10-30",
                "accession_number": "ACC-OVERLAP",
                "form": "4",
            },
            {
                "issuer_cik": "320193",
                "issuer_name": "APPLE INC",
                "issuer_ticker": "AAPL",
                "insider_name": "Tim Cook",
                "insider_position": "CEO",
                "transaction_code": "P",
                "transaction_type": "Purchase",
                "is_open_market_purchase": True,
                "is_10b5_1_plan": False,
                "is_derivative": False,
                "security_title": "Common Stock",
                "shares": 200.0,
                "price_per_share": 230.0,
                "value": 46_000.0,
                "transaction_date": "2026-12-09",
                "filing_date": "2026-12-10",
                "accession_number": "ACC-HOT-ONLY",
                "form": "4",
            },
        ]
    )

    prefer_bulk = harmonize_insider_transactions(bulk=bulk, hot=hot, prefer="bulk")
    assert prefer_bulk.schema == HARMONIZED_INSIDER_SCHEMA
    assert prefer_bulk.height == 2
    by_acc = {row["accession_number"]: row for row in prefer_bulk.to_dicts()}
    assert by_acc["ACC-OVERLAP"]["data_source"] == DATA_SOURCE_BULK
    assert by_acc["ACC-OVERLAP"]["transaction_date"] == "2024-10-28"
    assert by_acc["ACC-OVERLAP"]["insider_cik"] == "0001000001"
    assert by_acc["ACC-HOT-ONLY"]["data_source"] == DATA_SOURCE_HOT
    assert by_acc["ACC-HOT-ONLY"]["issuer_cik"] == "0000320193"
    assert by_acc["ACC-HOT-ONLY"]["insider_cik"] is None

    prefer_hot = harmonize_insider_transactions(bulk=bulk, hot=hot, prefer="hot")
    overlap_hot = prefer_hot.filter(pl.col("accession_number") == "ACC-OVERLAP").to_dicts()[0]
    assert overlap_hot["data_source"] == DATA_SOURCE_HOT
    assert overlap_hot["transaction_date"] == "2024-10-29"
