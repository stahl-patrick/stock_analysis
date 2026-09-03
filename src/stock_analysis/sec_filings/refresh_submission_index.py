from __future__ import annotations

import json
from pathlib import Path

from edgar.entity import download_entity_submissions_from_sec


def refresh_submission_index(
    cik: int | str,
    local_storage_path: Path | str,
) -> Path:
    normalized_cik = str(int(cik)).zfill(10)
    payload = download_entity_submissions_from_sec(int(normalized_cik))
    if payload is None:
        raise LookupError(f"No SEC submissions found for CIK {normalized_cik}")

    submissions_dir = Path(local_storage_path).expanduser() / "submissions"
    submissions_dir.mkdir(parents=True, exist_ok=True)

    target_path = submissions_dir / f"CIK{normalized_cik}.json"
    temporary_path = target_path.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary_path.replace(target_path)
    return target_path