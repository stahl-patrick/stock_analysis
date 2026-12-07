# Five-table Power BI model

The local PBIP model supports calendar-period company fundamentals, daily filing-price
comparisons, and a company quality-KPI screener. The daily quotation source is the canonical
daily-prices contract; the semantic layer does not delete source data.

## Tables and grains

| Table | Grain/source | Purpose |
|---|---|---|
| Date | One calendar day, 1990 through the end of next year | Year, sortable `2026-q1`, `yyyyMM`, ISO date, and Year/Quarter/Month/Date hierarchy |
| Company | One CIK from `companies/companies.parquet` | Ticker, name, combined label, sector, exchanges, and a single Is Listed boolean |
| Basic Metrics | One `(cik, period_end)` from `basics/bulk_company_basics.parquet` | Discrete quarterly flows, balance-sheet snapshots, and first-available filing provenance |
| Features | One `(cik, period_end)` from `quality_features/bulk_features.parquet` | Quality KPIs only: TTM, growth, FCF, profitability, Piotroski, issuance, and ROA |
| Stock Quotations | One `(cik, trade_date)` from `market_data/selected_company_prices.parquet` | Selected company security's daily OHLCV and filing-window measures |

Watchlist, beneficial-owner, insider, red-flag, and market-feature tables are not imported.
Their separate useful outputs remain available. FCF yield, market capitalization,
momentum, and red flags are deliberately not part of Features.

## Calendar periods are not disclosure dates

Power Query derives `calendar_date = end_of_quarter(period_end - 15 days)` in Basic Metrics
and Features. This reproduces the existing quarter assignment; for example, a fiscal quarter
ending 2023-04-01 belongs to calendar 2023-q1. Values are **not prorated** into exact calendar
months or quarters. An off-calendar reporting interval remains a reported fiscal interval
assigned to one calendar bucket.

Date relates actively to those assigned dates, while Stock Quotations relates to actual trading
dates. The true fiscal period end and SEC filing date remain separate fields. Calendar months
show quarterly observations only at assigned quarter ends, not fabricated monthly revenue.

Flow measures (revenue, net income, operating income, operating cash flow, cost of revenue,
SG&A, depreciation/amortization, capital expenditure, and goodwill impairment) sum
the selected discrete quarters. An annual chart therefore sums the quarters assigned to that
calendar year, not the issuer's fiscal year. `Reported Quarters` provides coverage context:
partial years remain partial and are not annualized. Rare source periods that land in the same
calendar bucket retain their original grain; no row is silently removed to force four entries.

Balance-sheet measures select the latest fiscal period in the date selection for one company;
they do not sum balances across quarters. Multi-company balance totals are blank rather than
implicitly combining mismatched observation dates.

## Company and exchange filtering

Company keeps its unique CIK. `Ticker` is the first SEC display ticker; `Company` combines that
ticker (or CIK when missing) with the name. `Exchanges` is a sorted, deduplicated, uppercase list.

`Is Listed` (`is_listed` in the import query) is the only Company boolean. It is True when
at least one exact exchange token is `NASDAQ`, `NYSE`, `NYSE AMERICAN`, or `CBOE`. These are the
recognized US listing venues for this model. OTC-only, empty, missing, or unrecognized exchange
metadata yields False: this means **no recognized listing in the current metadata**, not proof
that the company is private. Being a public company or an SEC filer is not equivalent to having
an exchange listing. A nonempty ticker alone is not listing evidence.

The `Exchanges` slicer selects whole listing combinations, not individual tokens. For all NASDAQ
members, select `NASDAQ` and any displayed combinations containing that token (for example,
`NASDAQ | OTC`); multi-select combines those choices with OR. The Is Listed filter then
intersects with that selection. Multiple listings never duplicate fact rows. All listing
attributes describe the **current** company dimension, not historical exchange membership.

The quotation table retains its actual ticker, source, adjustment label, and nullable adjustment
flag: the ticker is in the provider's form (Alpaca writes `BRK.B` where SEC writes `BRK-B`),
and an ad-hoc Stooq series can differ from the Company's first display ticker for multi-class
issuers. It does not require a native Stooq symbol.

The market refresh selects Alpaca SIP raw prices for each company's primary ticker, with
optional Stooq/unknown history before the first SIP observation or for companies without SIP.
It does not fill later gaps from Stooq. The M partition imports that selected output; an empty
file or duplicate `(cik, trade_date)` / `(ticker, trade_date)` fails refresh. Stooq's basis
is unknown, so a chart crossing the source boundary is not a continuous adjusted series.
The primary ticker is today's first SEC ticker (for Stooq history, the current ticker order
and full-history liquidity), not a point-in-time security master. Other observations stay in
canonical parquet but are not imported into this company-grain table.

The partition expects the selected output's columns and native Date field. Offline tests check generated schema,
source/basis selection contracts, key guards, and existing report bindings; they do not execute
M or DAX. Power BI Desktop refresh remains required for runtime acceptance.

## Feature aggregation and screener

Every feature measure selects one company's latest fiscal period **within the calendar-date
selection**. No date selection means the latest available feature row. `Feature Period End`
and `Feature Filing Date` disclose that observation. This is a period-based retrospective
screener, not a "known as of selected date" simulation.

The same period is used for every KPI, including quarterly Free Cash Flow. A null KPI on that row
stays null; it is not replaced by an older non-null observation. TTM values are not added over
quarters, ratios are not summed or averaged over history, and multi-company feature totals
are blank. Quality-feature coverage starts later than raw fundamentals because the source
requires sufficient rolling history.

## Filing-price comparison

All comparison measures require exactly one Basic Metrics row, identified in the filing table
by company, period end, submission number, and filing date. They return blank at ambiguous
multi-filing totals. Price lookup removes the calendar-period date filter while explicitly
retaining the filing's company CIK.

| Measure | Definition |
|---|---|
| Prior Trading Date / Prior Close | Last available trading observation strictly before filing date, within 7 calendar days |
| Filing Day Close | Exact recorded filing date's close; blank on non-trading days or absent quotes |
| Next Trading Date / Next Close | First available trading observation strictly after filing date, within 7 calendar days |
| Filing Window Price Change | `(next_close - prior_close) / prior_close`, only when both exist, prior close is positive, and source and adjustment match |
| Closing Price | Last close within the selected dates for a single company; daily chart yields that day's close |
| Filing Price Marker | Close on a recorded filing date using the inactive Date-to-Filing Date relationship; daily points only |

The seven-day bounds are explicit calendar-day tolerances, not seven trading sessions.
Missing or stale prices remain blank, including the derived return. Daily markers on a
non-trading disclosure date are absent; the filing table still shows the disclosure date.

**These are observed disclosure-window prices, not verified original earnings reactions.**
The bulk parser records the filing that first made each quarter available (see
[bulk filing provenance](basics.md#bulk-filing-provenance)), but the values may be later
restatements. Quarters filed before XBRL tagging or before a listing carry a later report's
date, so a historical quarter and a newer quarter can share a filing date. The model preserves
these facts rather than relabeling that date as the original announcement.

Daily data has no acceptance-time alignment; a filing-day close can precede an after-hours
filing. Earnings may already have been disclosed in an earlier press release or 8-K. Stored
prices have no version history, dividends, or reliable delisting returns; Stooq history has
unknown adjustment semantics; and bulk fundamentals may include restatements. Neither the charts nor
the window return demonstrate causation or point-in-time investability. Raw SIP returns
also do not correct for splits or dividends.

## Report views

The **Growth trends** page plots one line per selected company against a `Date[Year Quarter]`
axis: Revenue TTM (scale), Revenue growth YoY (rate), Free cash flow margin TTM (cash
conversion), and Rule of 40 (growth + operating margin). Companies enter the chart through the
Company slicer and appear as the chart's series, so several fiscal calendars can be compared on
one shared calendar-quarter axis. The four charts do not cross-filter each other; the company,
year, listing-status, and exchange slicers establish the shared context.

These charts use the **Trend by quarter** measures, not the screener measures. The screener
measures pin every value to the single latest period per company, which is correct for a
one-row-per-company table and wrong for a time axis. The trend measures instead resolve the
value within whatever quarter the axis supplies; a quarter with no filed period stays blank
(a gap in the line, not a zero), and the rare calendar bucket holding two period ends resolves
to the later one.

The **Quality comparison** page is one row per selected company: the combined ticker/name
label, the observation dates, and all seventeen quality measures in columns, each at that
company's latest available period within the selected year(s). Horizontal scrolling
accommodates the full metric set without reducing the model to a composite score. Its
exchange filters use the same Company dimension.
