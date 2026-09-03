from __future__ import annotations

import json

import pytest

from stock_analysis.sec_filings import refresh_submission_index as refresh_module


def test_refresh_submission_index_overwrites_cik_file(tmp_path, monkeypatch):
    submissions_dir = tmp_path / "submissions"
    submissions_dir.mkdir()
    target_path = submissions_dir / "CIK0000789019.json"
    target_path.write_text('{"stale": true}', encoding="utf-8")
    fresh_payload = {"cik": "789019", "filings": {"recent": {"accessionNumber": ["new"]}}}

    monkeypatch.setattr(
        refresh_module,
        "download_entity_submissions_from_sec",
        lambda cik: fresh_payload if cik == 789019 else None,
    )

    result = refresh_module.refresh_submission_index("0000789019", tmp_path)

    assert result == target_path
    assert json.loads(target_path.read_text(encoding="utf-8")) == fresh_payload
    assert not target_path.with_suffix(".json.tmp").exists()


def test_refresh_submission_index_preserves_existing_file_when_cik_is_missing(tmp_path, monkeypatch):
    submissions_dir = tmp_path / "submissions"
    submissions_dir.mkdir()
    target_path = submissions_dir / "CIK0000789019.json"
    target_path.write_text('{"cached": true}', encoding="utf-8")
    monkeypatch.setattr(refresh_module, "download_entity_submissions_from_sec", lambda cik: None)

    with pytest.raises(LookupError, match="CIK 0000789019"):
        refresh_module.refresh_submission_index(789019, tmp_path)

    assert json.loads(target_path.read_text(encoding="utf-8")) == {"cached": True}