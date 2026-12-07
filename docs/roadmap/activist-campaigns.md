# Activist campaign case studies

## Goal

Build a research and teaching view of public activist-investor campaigns: identify the
campaign and its stated plan, show the people and notable events with source links, and
compare the target's financial and market history before and after the campaign. The view
is descriptive; it must not imply that the campaign caused subsequent changes.

Use **one Streamlit page for all campaigns**. A campaign selector changes the case study
shown on that page; new studies are catalog records, not new pages.

## Data model

Keep the campaign, event, and financial grains separate:

- **Campaign** — stable id, target CIK, activist, start date and its definition, demands,
  outcome, annotation status, and source references.
- **Event** — campaign id, event date, filing/publication date when known, type, party,
  description, source URL, and confidence. Missing dates and unknown outcomes stay missing.
- **People** — campaign id, person, role, start/end dates, and source. Add when the pilot
  annotations have been checked.
- **Financial observations** — reuse the project's quarterly `basics` data and daily
  adjusted market series; do not copy them into the campaign catalog.

## Tier 1 — prove the case-study experience (free SEC data + existing project data)

### Stage 1: candidate catalog and single-page prototype — done

- Version-controlled catalog and single selector-driven Streamlit page shipped with
  filtered `pl.scan_parquet` loading. See [activist-campaigns.md](../data-models/activist-campaigns.md).

### Stage 2: source-backed pilot annotations — done

- Verified all five pilots (Trian/P&G, Engine No. 1/ExxonMobil, Trian/Disney,
  Icahn/Illumina, Elliott/Southwest) against primary SEC EDGAR filings (`PREC14A`,
  `DEFC14A`, `DFAN14A`, `SC 13D` / `SCHEDULE 13D/A`, and `8-K` Items `1.01`, `2.01`,
  `5.02`, `5.07`).
- Recorded event dates, filing dates, accession numbers, demands, outcomes, and key
  people (`reference/activism/{campaigns,events,people}.csv`).
- Updated the pre-campaign baseline to require `filing_date < start_date`.

### Stage 3: reusable SEC event extraction

- Extend the existing 13D extraction to retain Item 4 purpose text, event date, filer
  identity, and accession-level source information for structured filings; parse legacy
  filing text where practical.
- Add proxy contest forms (including dissident, management, and exempt-solicitation
  materials); use `edgar.proxy` for party classification and filing timelines.
- Extend 8-K events for cooperation/settlement agreements, vote results, bylaw changes,
  asset sales, restructuring, strategic reviews, and leadership changes.
- Retain Forms 3/4/5 only as Section 16 observations. Do not use Form 4 as a general
  activist-trading feed: most activists below 10% are not required to file it.
- Publish a reviewable campaign/event dataset with source provenance and a human-review
  status; automated detection proposes candidates but does not silently certify them.

**Exit:** one repeatable, test-covered refresh builds campaign candidates and SEC events,
and produces the same event shape used by the page.

### Stage 4: financial comparison and interpretation

- Use at least four pre-campaign and eight post-campaign reported quarters where available.
- Show revenue, operating margin, free cash flow, leverage, share count, capex, buybacks,
  and dividends; retain period-end and filing provenance.
- Show target total return versus IVV from the first observed date, event-window returns,
  and the sample's actual start/end dates.
- Add matched peers only after sector/size matching and data-availability rules are
  specified. Distinguish period end from filing/publication date.
- Explicitly flag restatements, survivorship/selection bias, unobserved stake changes,
  and missing data. Do not state causal impact from a before/after chart.

**Exit:** each case study is reproducible and links figures/events to their source and
discloses missingness and attribution limits.

## Tier 2 — additional systems and broader coverage

Add these only after the Tier 1 source-backed pilots work:

1. **Historical news:** use the existing Alpaca News/Benzinga entitlement if its history,
   terms, and coverage meet the pilot needs; measure ticker/date coverage first. Evaluate
   GDELT as a free alternative for volume/attention trends, not as a substitute for
   reliable article text.
2. **13F positions:** add a separate manager-quarter observation table and activist
   whitelist. It can provide quarterly position context, but not daily trades or a complete
   stake history.
3. **Campaign materials outside filings:** capture activist websites and Wayback snapshots
   with retrieval date and URL provenance.
4. **Market context:** add FINRA short interest and matched comparison companies with
   explicit release dates and methodology.
5. **Current monitoring:** consider Google News/Yahoo feeds or Reddit only with stable
   access, documented terms, and a defined role; expect limited/no reliable historical
   coverage.
6. **Scale discovery:** search EDGAR index filings for known activist entities, then run
   a human review queue. Schedule only after refresh volume, rate limits, retries, and
   failure reporting are tested.

## Tier 3 — paywalled or unavailable

- Commercial activism databases (e.g. FactSet SharkRepellent, Diligent/Activist Insight,
  Bloomberg, Capital IQ).
- ISS/Glass Lewis original recommendations, unless included in public filings or quoted
  by an accessible source.
- Full historical news articles and archive access from Reuters, Bloomberg, WSJ, and FT.
- Earnings-call transcripts and historical analyst estimates.
- X/Twitter data without an affordable, permitted API entitlement.
- Private engagements, confidential settlement terms, unreported activist trades below
  applicable disclosure thresholds, and campaigns that never become public. These are
  not recoverable by scraping and must remain explicit coverage gaps.

## Measurement and data-quality rules

- Keep **event date** separate from **public filing date**. Disclosure deadlines changed;
  never infer public knowledge from the event date alone.
- A 13D filing generally indicates more than 5% beneficial ownership plus intent to
  influence; campaigns below 5% may only become visible through proxy materials or news.
- Form 4 reports only Section 16 persons. A proxy nominee is not an insider before
  appointment/election unless another reporting obligation applies.
- 13D amendments and Item 5(c), 13F quarters, and Forms 3/4/5 are discrete observations,
  not a continuous daily ownership series.
- Preserve `null` separately from zero. Do not interpolate a reported stake or financial
  values across unknown periods.
- Fundamentals are restatable and may reflect later information; current-universe price
  data are not point-in-time/survivorship-free. Show source limitations alongside results.
- Treat case studies and screening as educational research, not investment advice.
