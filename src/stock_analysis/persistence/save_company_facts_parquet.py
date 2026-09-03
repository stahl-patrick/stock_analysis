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

    pd.DataFrame([company_facts.as_flat_record()]).to_parquet(output_path, index=False)
    return output_path


def _safe_path_part(value: str) -> str:
    return str(value).strip().replace("/", "_").replace("\\", "_")