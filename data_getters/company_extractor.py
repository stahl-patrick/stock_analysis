from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

PROJECT_ROOT = Path(os.environ.get("PWD", Path(__file__).parent.parent))
DEFAULT_PARQUET_PATH = PROJECT_ROOT / "data" / "companies" / "companies.parquet"


@dataclass
class CompanyRecord:
    cik: str                                       # zero-padded 10 digits (join key)
    name: str
    tickers: str                                   # comma-separated e.g. "MSFT"
    exchanges: str                                 # comma-separated e.g. "Nasdaq"
    sic: Optional[str]                             # SIC code e.g. "7372"
    sic_description: Optional[str]                 # e.g. "Services-Prepackaged Software"
    business_category: Optional[str]               # e.g. "Operating Company", "REIT", "Bank"
    entity_type: Optional[str]
    fiscal_year_end: Optional[str]                 # MMDD e.g. "0630"
    state_of_incorporation: Optional[str]          # e.g. "WA"
    state_of_incorporation_description: Optional[str]
    description: Optional[str]


def extract_company(company) -> CompanyRecord:
    """Extract company-level attributes from an edgar.Company object.

    This is a dimension record — call once per company, not per filing.
    Join to FilingRecord on `cik`.
    """
    data = company.data

    def field(name: str):
        return getattr(data, name, None) or None

    tickers = field("tickers") or []
    exchanges = field("exchanges") or []

    business_category = None
    try:
        business_category = company.business_category
    except Exception:
        pass

    return CompanyRecord(
        cik=str(company.cik).zfill(10),
        name=company.name or "",
        tickers=", ".join(tickers),
        exchanges=", ".join(exchanges),
        sic=str(field("sic")) if field("sic") is not None else None,
        sic_description=field("sic_description"),
        business_category=business_category,
        entity_type=field("entity_type"),
        fiscal_year_end=field("fiscal_year_end"),
        state_of_incorporation=field("state_of_incorporation"),
        state_of_incorporation_description=field("state_of_incorporation_description"),
        description=field("description"),
    )


def to_dataframe(records: list[CompanyRecord]) -> pd.DataFrame:
    return pd.DataFrame([asdict(r) for r in records])


def save_companies_parquet(records: list[CompanyRecord], path: Path = DEFAULT_PARQUET_PATH) -> None:
    """Write company records to Parquet, appending to existing file if present.

    Deduplicates on `cik` — newer records overwrite older ones.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    new_table = pa.Table.from_pandas(to_dataframe(records), preserve_index=False)

    if path.exists():
        existing = pq.read_table(path).to_pandas()
        new_df = new_table.to_pandas()
        merged = (
            pd.concat([existing, new_df])
            .drop_duplicates(subset=["cik"], keep="last")
            .reset_index(drop=True)
        )
        pq.write_table(pa.Table.from_pandas(merged, preserve_index=False), path)
    else:
        pq.write_table(new_table, path)


def load_companies_parquet(path: Path = DEFAULT_PARQUET_PATH) -> pd.DataFrame:
    """Load company Parquet file as a DataFrame."""
    path = Path(path)
    if not path.exists():
        return pd.DataFrame()
    return pq.read_table(path).to_pandas()


if __name__ == "__main__":
    import json
    import edgar

    edgar.set_identity("patrick.stahl@gmail.com")
    edgar.use_local_storage(os.path.expanduser("~/data/edgar"))

    company = edgar.Company("MSFT")
    record = extract_company(company)
    print(json.dumps(asdict(record), indent=2, default=str))

    save_companies_parquet([record])
    print(f"\nSaved to {DEFAULT_PARQUET_PATH}")

    df = load_companies_parquet()
    print(f"Loaded back: {len(df)} row(s)")
    print(df[["cik", "name", "tickers", "sic", "sic_description", "business_category"]].to_string(index=False))
