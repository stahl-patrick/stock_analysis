from __future__ import annotations

import polars as pl

UNIVERSE_SCHEMA = {
    "ticker": pl.String,
    "cik": pl.String,
    "company_ticker": pl.String,
    "instrument_type": pl.String,
}

# IVV is the US benchmark; the regional ETFs feed cross-market regime research (global breadth).
BENCHMARK_TICKERS: tuple[str, ...] = (
    "IVV",
    "EFA", "VGK", "EZU",  # developed ex-US, Europe, Eurozone
    "EWJ", "EWY", "EWT",  # Japan, South Korea, Taiwan
    "EEM", "FXI", "EWZ", "INDA",  # emerging markets, China, Brazil, India
)


def build_alpaca_price_universe(
    companies: pl.DataFrame,
    ciks: list[str] | None = None,
    *,
    benchmark_tickers: tuple[str, ...] = BENCHMARK_TICKERS,
) -> pl.DataFrame:
    """One Alpaca symbol per SEC company, plus benchmark and regional index ETFs.

    A company's symbol is its first SEC ticker (the companies dimension's primary
    ticker), skipped when that listing is OTC, which Alpaca's SIP feed does not cover.
    SEC writes share classes as `BRK-B`; Alpaca uses `BRK.B`. `ciks` limits the
    universe, e.g. to companies with fundamentals. Benchmarks have no CIK.
    """
    primary = companies.filter(pl.col("tickers").is_not_null()).select(
        pl.col("cik").cast(pl.String).str.zfill(10),
        pl.col("tickers").str.split("|").list.first().str.strip_chars().str.to_uppercase().alias("company_ticker"),
        pl.col("exchanges").str.split("|").list.first().str.to_uppercase().alias("_exchange"),
    )
    if ciks is not None:
        primary = primary.filter(pl.col("cik").is_in(ciks))
    stocks = (
        primary.filter(
            pl.col("company_ticker").str.contains(r"^[A-Z0-9-]+$")
            & (pl.col("_exchange").is_null() | (pl.col("_exchange") != "OTC"))
        )
        .with_columns(
            pl.col("company_ticker").str.replace_all("-", ".").alias("ticker"),
            pl.lit("STOCK").alias("instrument_type"),
        )
        .unique(subset=["cik"], keep="first")
    )
    # A symbol claimed by two companies cannot be attributed; leave both out.
    stocks = stocks.filter(~pl.col("ticker").is_duplicated())
    benchmarks = pl.DataFrame(
        {
            "ticker": list(benchmark_tickers),
            "cik": [None] * len(benchmark_tickers),
            "company_ticker": [None] * len(benchmark_tickers),
            "instrument_type": ["ETF"] * len(benchmark_tickers),
        },
        schema=UNIVERSE_SCHEMA,
    ).filter(~pl.col("ticker").is_in(stocks["ticker"].to_list()))
    return pl.concat([stocks.select(list(UNIVERSE_SCHEMA)), benchmarks]).sort("ticker")
