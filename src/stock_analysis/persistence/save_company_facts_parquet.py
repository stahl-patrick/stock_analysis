from __future__ import annotations

from pathlib import Path

import pandas as pd

from stock_analysis.company_facts import CompanyFacts


def save_company_facts_parquet(
    company_facts: CompanyFacts,
    output_root: Path | str,
) -> Path:
    output_root = Path(output_root)
    company_ticker = _safe_path_part(company_facts.company_ticker or f"CIK{company_facts.cik}")
    submission_number = _safe_path_part(company_facts.submission_number)

    output_path = (
        output_root
        / company_ticker
        / f"{company_ticker}_{submission_number}.parquet"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)

    frame = pd.DataFrame([company_facts.as_flat_record()])
    # Numeric facts must be a stable float dtype even when the value is None; otherwise
    # an all-null single-row column is written as a null-typed column, which clashes with
    # float64 in other filings' files when the parsed_submissions tree is read together.
    fact_columns = [c for c in company_facts.facts if c in frame.columns]
    frame[fact_columns] = frame[fact_columns].astype("float64")
    frame.to_parquet(output_path, index=False)
    return output_path


def _safe_path_part(value: str) -> str:
    return str(value).strip().replace("/", "_").replace("\\", "_")