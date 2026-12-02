from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import polars as pl
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


def configure_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def load_project_env(project_root: Path = PROJECT_ROOT) -> None:
    load_dotenv(project_root / ".env", override=False)


def get_sec_identity() -> str:
    identity = os.getenv("SEC_IDENTITY", "").strip()
    if not identity or identity == "Your Name your.email@example.com":
        raise RuntimeError(
            "Set SEC_IDENTITY in the environment or repository .env before SEC requests "
            "(e.g. SEC_IDENTITY='Your Name you@example.com')."
        )
    return identity


def get_edgar_storage_path(override: str | Path | None = None) -> Path:
    raw = override or os.getenv("EDGAR_LOCAL_STORAGE_PATH") or "~/data/edgar"
    return Path(raw).expanduser()


def write_parquet_atomic(df: pl.DataFrame, path: Path, **kwargs: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    try:
        df.write_parquet(temporary_path, **kwargs)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return path


def write_json_atomic(payload: dict[str, Any] | list[Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return path
