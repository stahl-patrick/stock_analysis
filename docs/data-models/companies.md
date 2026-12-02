# `companies` (dimension)

The **company dimension** — the single source of truth for descriptive, company-level
attributes. One row per `cik`. Every fact table (`basics`, `quality_features`, `red_flags`,
`watchlist`, ownership) keys on `cik` and joins back here for names, tickers, and sector,
rather than duplicating them onto each row.

Built by [full_company_info.ipynb](../../notebooks/full_company_info.ipynb) from the SEC bulk
submissions archive (edgartools `get_company_dataset`), then enriched with sector
classification via
[add_sector_classification()](../../src/stock_analysis/basics/add_company_sector.py).
Output: `data/modelled/companies/companies.parquet`.

| Attribute | Description |
|---|---|
| `cik` | Zero-padded 10-digit SEC CIK. Primary key; the join key for every fact table. |
| `name` | Company name as filed. |
| `is_company` | True for operating companies (vs. individual filers). |
| `tickers` | Pipe-delimited tickers (a company can have several share classes). The watchlist takes the first as its display ticker. |
| `exchanges` | Pipe-delimited listing exchanges. |
| `sic`, `sic_description` | SEC Standard Industrial Classification code + label. |
| `sector` | Coarse SIC-division bucket (see [basics.md](basics.md) / building-blocks for the mapping). |
| `is_financial`, `is_utility`, `is_physical_goods` | Sector gate flags derived from `sic`. Financials are excluded from Altman Z, Sloan accruals, CFO/NI divergence, DSO trend, and Beneish; physical-goods gate inventory divergence; utilities are marked for separate leverage/capex treatment. |
| `state_of_incorporation`(`_description`), `fiscal_year_end`, `entity_type`, `ein` | Additional filed attributes. |

> **Coverage.** ~687k rows including many non-filing shells with no SIC (`sector = "unknown"`).
> The publicly-traded universe that actually flows through the fact pipelines joins cleanly
> (100% SIC coverage on the bulk `basics` companies).

> **Point-in-time.** Attributes are *current* values (one row per company). Joining to
> historical fact rows attaches today's sector/ticker to past periods — fine for SIC (rarely
> changes); an as-of (SCD-2) dimension would be needed if ticker changes/spin-offs ever matter.
