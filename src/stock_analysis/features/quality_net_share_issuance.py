from __future__ import annotations

import polars as pl

from stock_analysis.features.safe_ratio import safe_ratio


def add_net_share_issuance(basics: pl.DataFrame) -> pl.DataFrame:
    """Add `net_share_issuance`: negative of YoY growth in shares outstanding.

        shares_growth = common_shares_outstanding[t] / common_shares_outstanding[t-4] - 1
        net_share_issuance = -shares_growth

    Sign convention: buybacks (share count falling YoY) produce a POSITIVE value;
    dilution (share count rising YoY) produces a NEGATIVE value.

    Requires `basics` to have `common_shares_outstanding`.
    """
    shares_growth = (
        safe_ratio(pl.col("common_shares_outstanding"),
               pl.col("common_shares_outstanding").shift(4).over("cik"))
        - 1
    )
    return basics.with_columns((-shares_growth).alias("net_share_issuance"))
