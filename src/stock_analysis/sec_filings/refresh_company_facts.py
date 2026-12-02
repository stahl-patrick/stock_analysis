from __future__ import annotations

import json
from pathlib import Path

from edgar.entity.entity_facts import download_company_facts_from_sec


def refresh_company_facts(
    cik: int | str,
    local_storage_path: Path | str,
) -> Path:
    """Fetch the current SEC Company Facts JSON for one CIK and atomically persist it."""
    normalized_cik = str(int(cik)).zfill(10)
    payload = download_company_facts_from_sec(int(normalized_cik))
    if not payload:
        raise LookupError(f"No SEC company facts found for CIK {normalized_cik}")

    facts_dir = Path(local_storage_path).expanduser() / "companyfacts"
    facts_dir.mkdir(parents=True, exist_ok=True)

    target_path = facts_dir / f"CIK{normalized_cik}.json"
    temporary_path = target_path.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary_path.replace(target_path)
    return target_path
