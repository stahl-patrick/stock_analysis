from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl

SORT_COLUMNS = ("cik", "ticker", "adjustment", "trade_date")
ROW_GROUP_SIZE = 100_000


def sink_daily_prices_by_company(frame: pl.LazyFrame, path: Path, *, groups: int = 16) -> None:
    """Write daily prices ordered by cik, ticker, adjustment and trade_date.

    Readers filter by company (the dashboard reads one cik at a time), and Parquet row-group
    statistics then skip almost the whole file. A single global sort of ~16M rows needs
    ~7.5 GB, so CIKs are split into `groups` contiguous ranges that are sorted and written
    one at a time; rows without a cik (benchmarks such as IVV) come last.
    """
    if groups < 1:
        raise ValueError("groups must be positive")
    ciks = frame.select(pl.col("cik").drop_nulls().unique().sort()).collect()["cik"].to_list()
    size = max(1, -(-len(ciks) // groups))
    selections = [
        pl.col("cik").is_between(pl.lit(ciks[index]), pl.lit(ciks[min(index + size, len(ciks)) - 1]))
        for index in range(0, len(ciks), size)
    ]
    selections.append(pl.col("cik").is_null())
    with TemporaryDirectory(dir=path.parent) as temporary:
        parts = []
        for number, selection in enumerate(selections):
            part = Path(temporary) / f"part_{number:03d}.parquet"
            frame.filter(selection).sort(SORT_COLUMNS).sink_parquet(part, engine="streaming")
            parts.append(part)
        pl.scan_parquet(parts).sink_parquet(
            path, engine="streaming", row_group_size=ROW_GROUP_SIZE, maintain_order=True
        )
