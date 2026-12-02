from __future__ import annotations

import json
from pathlib import Path

import pytest

from stock_analysis.sec_filings import refresh_company_facts as refresh_module
from stock_analysis.sec_filings.refresh_company_facts import refresh_company_facts


def test_refresh_company_facts_overwrites_cik_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    facts_dir = tmp_path / "companyfacts"
    facts_dir.mkdir(parents=True)
    target = facts_dir / "CIK0000789019.json"
    target.write_text(json.dumps({"cik": 789019, "facts": {"old": True}}), encoding="utf-8")

    monkeypatch.setattr(
        refresh_module,
        "download_company_facts_from_sec",
        lambda cik: {"cik": cik, "entityName": "MICROSOFT CORP", "facts": {"us-gaap": {}}},
    )

    written = refresh_company_facts("789019", tmp_path)
    assert written == target
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["entityName"] == "MICROSOFT CORP"
    assert not target.with_suffix(".json.tmp").exists()


def test_refresh_company_facts_preserves_existing_file_when_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    facts_dir = tmp_path / "companyfacts"
    facts_dir.mkdir(parents=True)
    target = facts_dir / "CIK0000789019.json"
    original = json.dumps({"cik": 789019, "facts": {"keep": True}})
    target.write_text(original, encoding="utf-8")

    monkeypatch.setattr(refresh_module, "download_company_facts_from_sec", lambda cik: {})

    with pytest.raises(LookupError, match="0000789019"):
        refresh_company_facts(789019, tmp_path)
    assert target.read_text(encoding="utf-8") == original
