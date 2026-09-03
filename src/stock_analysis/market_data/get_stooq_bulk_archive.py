from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path


DEFAULT_STOOQ_BULK_URL = "https://stooq.com/db/h/?b=d_us_txt"
REQUEST_TIMEOUT_SECONDS = 120


class StooqBrowserDownloadRequiredError(RuntimeError):
    """Raised when Stooq returns browser verification content instead of a ZIP."""


@dataclass(frozen=True)
class StooqAcquisitionSummary:
    archive_path: str
    manifest_path: str
    acquired_at: str
    source: str
    byte_size: int
    sha256: str


def _copy_local_source(source_path: Path, temporary_path: Path) -> None:
    if source_path.resolve() == temporary_path.resolve():
        return
    with source_path.open("rb") as source, temporary_path.open("wb") as target:
        shutil.copyfileobj(source, target, length=1024 * 1024)


def _download_source(url: str, temporary_path: Path, timeout_seconds: int) -> None:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "stock-analysis/0.1 Stooq bulk downloader"},
    )
    with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
        content_type = response.headers.get_content_type()
        if content_type in {"text/html", "application/xhtml+xml"}:
            raise StooqBrowserDownloadRequiredError(
                "Stooq returned browser-verification content. Download d_us_txt.zip "
                "through the Stooq bulk-data page and pass source_path."
            )
        with temporary_path.open("wb") as target:
            shutil.copyfileobj(response, target, length=1024 * 1024)


def _validate_archive(path: Path) -> None:
    if not zipfile.is_zipfile(path):
        prefix = path.read_bytes()[:200].lower()
        if b"<html" in prefix or b"javascript" in prefix:
            raise StooqBrowserDownloadRequiredError(
                "Stooq returned browser-verification content instead of d_us_txt.zip. "
                "Download the archive in a browser and pass source_path."
            )
        raise ValueError(f"Downloaded Stooq artifact is not a valid ZIP archive: {path}")

    with zipfile.ZipFile(path) as archive:
        members = [
            name
            for name in archive.namelist()
            if name.lower().startswith("data/daily/us/") and name.lower().endswith(".us.txt")
        ]
        if not members:
            raise ValueError("Stooq ZIP contains no data/daily/us/**/*.us.txt members")
        bad_member = archive.testzip()
        if bad_member is not None:
            raise ValueError(f"Stooq ZIP failed CRC validation at member: {bad_member}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_manifest(path: Path, summary: StooqAcquisitionSummary) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(asdict(summary), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary_path.replace(path)


def get_stooq_bulk_archive(
    output_path: Path,
    *,
    source_path: Path | None = None,
    url: str = DEFAULT_STOOQ_BULK_URL,
    timeout_seconds: int = REQUEST_TIMEOUT_SECONDS,
) -> StooqAcquisitionSummary:
    """Acquire and validate the latest Stooq US daily bulk archive.

    Stooq may require interactive browser verification. When direct download is
    unavailable, download ``d_us_txt.zip`` in a browser and provide ``source_path``.
    Only the latest archive and manifest are retained.
    """
    output_path = output_path.expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    source = str(source_path.expanduser().resolve()) if source_path is not None else url

    temporary_file = tempfile.NamedTemporaryFile(
        prefix=f"{output_path.name}.",
        suffix=".tmp",
        dir=output_path.parent,
        delete=False,
    )
    temporary_path = Path(temporary_file.name)
    temporary_file.close()

    try:
        if source_path is not None:
            resolved_source = source_path.expanduser().resolve()
            if not resolved_source.is_file():
                raise FileNotFoundError(f"Stooq source archive not found: {resolved_source}")
            _copy_local_source(resolved_source, temporary_path)
        else:
            _download_source(url, temporary_path, timeout_seconds)

        _validate_archive(temporary_path)
        acquired_at = datetime.now(timezone.utc).isoformat()
        byte_size = temporary_path.stat().st_size
        sha256 = _sha256(temporary_path)
        temporary_path.replace(output_path)

        manifest_path = output_path.with_suffix(".manifest.json")
        summary = StooqAcquisitionSummary(
            archive_path=str(output_path),
            manifest_path=str(manifest_path),
            acquired_at=acquired_at,
            source=source,
            byte_size=byte_size,
            sha256=sha256,
        )
        _write_manifest(manifest_path, summary)
        return summary
    finally:
        temporary_path.unlink(missing_ok=True)
