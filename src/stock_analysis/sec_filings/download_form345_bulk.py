from __future__ import annotations

import logging
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

logger = logging.getLogger(__name__)

FORM345_BASE_URL = (
    "https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets"
)


def iter_form345_quarters(
    start_year: int = 2016,
    end_year: int | None = None,
    end_quarter: int | None = None,
) -> list[tuple[int, int]]:
    """Return `(year, quarter)` pairs in ascending order through the requested end period."""
    today = date.today()
    final_year = end_year if end_year is not None else today.year
    final_quarter = (
        end_quarter
        if end_quarter is not None
        else ((today.month - 1) // 3 + 1 if final_year == today.year else 4)
    )
    if start_year < 2006:
        raise ValueError("SEC Form 3/4/5 bulk datasets start in 2006.")
    if not (1 <= final_quarter <= 4):
        raise ValueError(f"end_quarter must be between 1 and 4, got {final_quarter}")
    if (final_year, final_quarter) < (start_year, 1):
        return []

    quarters: list[tuple[int, int]] = []
    for year in range(start_year, final_year + 1):
        max_q = final_quarter if year == final_year else 4
        for quarter in range(1, max_q + 1):
            quarters.append((year, quarter))
    return quarters


def form345_zip_url(year: int, quarter: int) -> str:
    return f"{FORM345_BASE_URL}/{year}q{quarter}_form345.zip"


def _is_valid_zip(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 0 and zipfile.is_zipfile(path)


def download_form345_bulk(
    output_dir: Path,
    *,
    identity: str,
    start_year: int = 2016,
    end_year: int | None = None,
    end_quarter: int | None = None,
    overwrite: bool = False,
    min_interval_seconds: float = 0.25,
    timeout_seconds: float = 60.0,
) -> list[Path]:
    """Download quarterly SEC Form 3/4/5 bulk ZIP archives into `output_dir`.

    Skips valid ZIPs already on disk unless `overwrite=True`, writes atomically via a `.part`
    file, paces requests to respect SEC access limits, and skips unpublished quarters (404).
    """
    if not identity or not identity.strip():
        raise ValueError("A non-empty SEC User-Agent identity is required.")

    output_dir.mkdir(parents=True, exist_ok=True)
    downloaded: list[Path] = []
    last_request_at = 0.0

    for year, quarter in iter_form345_quarters(start_year, end_year, end_quarter):
        target = output_dir / f"{year}q{quarter}_form345.zip"
        if not overwrite and _is_valid_zip(target):
            logger.debug("Keeping existing %s", target.name)
            downloaded.append(target)
            continue

        elapsed = time.monotonic() - last_request_at
        if last_request_at > 0 and elapsed < min_interval_seconds:
            time.sleep(min_interval_seconds - elapsed)

        url = form345_zip_url(year, quarter)
        request = urllib.request.Request(url, headers={"User-Agent": identity.strip()})
        part_path = target.with_suffix(".zip.part")
        last_request_at = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
                part_path.write_bytes(response.read())
            if not zipfile.is_zipfile(part_path):
                part_path.unlink(missing_ok=True)
                raise ValueError(f"Downloaded file for {year}Q{quarter} is not a valid ZIP.")
            part_path.replace(target)
            logger.info("Downloaded %s (%.1f MB)", target.name, target.stat().st_size / 1e6)
            downloaded.append(target)
        except urllib.error.HTTPError as exc:
            part_path.unlink(missing_ok=True)
            if exc.code == 404:
                logger.info("Quarter %dQ%d not published on SEC yet (404); skipping.", year, quarter)
                continue
            raise
        except Exception:
            part_path.unlink(missing_ok=True)
            raise

    return downloaded
