# Home-Lab Refresh & Scheduling Guide

Simple, rerunnable CLI entry points under [../scripts/](../scripts/) for running the
`stock_analysis` data refresh unattended on a Linux home lab, either with the project
`.venv` (see [../README.md](../README.md)) or in the container described in section 4.

## 1. Environment Configuration (`.env`)

Copy [../.env.example](../.env.example) to `.env` (gitignored) and set:

```dotenv
SEC_IDENTITY="Your Name you@example.com"
EDGAR_LOCAL_STORAGE_PATH="~/data/edgar"

# Optional: only needed when running with --alpaca
ALPACA_API_KEY_ID=
ALPACA_API_SECRET_KEY=

# Optional (local discovery only): FRED/ALFRED macro data for refresh_fred_data.py / refresh_market_regimes.py
FRED_API_KEY=
```

Shell environment variables always take precedence over `.env`.

## 2. Entry Points

Scripts stage and replace individual output files and are safe to rerun. A refresh that
writes multiple files is not an atomic transaction across those files.

### Top-level scheduler (`scripts/run_schedule.py`)

```bash
# Daily (Mon–Fri 07:30 EET in the home lab): companyfacts.zip + fundamentals + watchlist + ownership + 8-K/NT events
.venv/bin/python scripts/run_schedule.py daily

# Daily with incremental Alpaca SIP bars for all companies with fundamentals, then corporate
# actions, total returns and listing history (scripts/refresh_corporate_actions.py)
.venv/bin/python scripts/run_schedule.py daily --alpaca

# Weekly (Sun ~07:30 EET): bulk submissions + companies dimension + full daily flow; with
# --alpaca also the delisted_prices step (security master + missing delisted-ticker SIP bars)
.venv/bin/python scripts/run_schedule.py weekly

# Resume a failed run from a specific step without re-downloading
.venv/bin/python scripts/run_schedule.py weekly --no-download --from fundamentals
```

`run_schedule.py` holds an exclusive non-blocking `flock` lock (`/tmp/stock_analysis_refresh.lock`)
so overlapping runs exit cleanly instead of colliding, writes a structured summary to
`data/modelled/run_status.json` (status, per-step durations, watchlist additions/removals, and
recent forensic filing events), and prepends a compact summary to
`data/modelled/run_history.json` (retaining up to 50 runs so the dashboard Home page can display
recent executions).

With `--alpaca`, the watchlist step fetches Alpaca SIP daily bars for the primary ticker of
every company with fundamentals (plus the benchmark `IVV` and 10 regional index ETFs), then rebuilds the market models;
the `corporate_actions` step follows. The weekly run then adds `delisted_prices`
(`scripts/backfill_delisted_prices.py --fetch`): it rebuilds `security_master.parquet`, fetches
raw SIP bars only for delisted/renamed ticker intervals that have none yet (the first run
backfills from 2016, later runs only newly delisted tickers), and rebuilds `total_return` and
`listing_history` ([data model](data-models/security-master.md)). Without `--alpaca`, the watchlist step rebuilds the market
models from the existing `daily_prices.parquet` when that file exists (`--refresh-market`
forces, `--skip-market` skips this). See [data-models/market-data.md](data-models/market-data.md)
for the universe and fetch rules. The same refresh without SEC ownership/event requests:

```bash
# Fetch SIP bars, then rebuild market models and the watchlist
.venv/bin/python scripts/refresh_watchlist.py --alpaca --skip-ownership --skip-events

# Rebuild market models and the watchlist from existing prices only
.venv/bin/python scripts/refresh_watchlist.py --refresh-market --skip-ownership --skip-events
```

Fetching is incremental per ticker with a one-day overlap; a ticker whose adjusted history
Alpaca has rebased is refetched in full. Tickers without stored history start on
2016-01-01, where Alpaca's SIP history begins, or at `--price-start`; on an empty data root
the first run fetches the whole history. Requests are paced to
`--alpaca-requests-per-minute` (default 180) in addition to bounded HTTP 429 retries.
Tickers are processed in groups of 300 and companies in groups of 500 for the model build.
On the full 2016–2026 history (2,950 tickers, 13.1 million bars) the model build peaked at
about 1.3 GiB and the total-return build at about 2.2 GiB; the first fill took 27 minutes.
Run jobs with a 4 GiB memory limit (see the home-lab deployment record).
OTC-only companies have no prices. The latest reference date and per-company
relative-staleness flag do not establish that the whole price table is current.

**Pre-2016 history (ad hoc, not scheduled):** download Stooq's `d_us_txt.zip` manually into
`data/raw/stooq/` and run `scripts/backfill_stooq_history.py` (see the table below). It needs
about 4 GiB of memory. Market models use this history only before a company's first SIP bar.
`--benchmarks-only` adds or replaces only the benchmark ETF history and keeps the Stooq
stock rows.

### Individual step scripts

| Script | Purpose | Common flags |
|---|---|---|
| [../scripts/refresh_companies.py](../scripts/refresh_companies.py) | Rebuild `companies.parquet` from local SEC submissions. | `--download` (pulls bulk `submissions.zip`) |
| [../scripts/refresh_fundamentals.py](../scripts/refresh_fundamentals.py) | Extract bulk `basics`, `quality_features`, and `red_flags` from `companyfacts/`. | `--download` (pulls `companyfacts.zip` + reference only), `--cik 0000789019` (repeatable per-CIK refresh), `--workers 4` |
| [../scripts/refresh_watchlist.py](../scripts/refresh_watchlist.py) | Optionally fetch Alpaca SIP prices (`--alpaca`, needs Alpaca keys) and rebuild market models, then publish `watchlist.parquet`, Form 4 / 13D / 13G ownership, and `NT 10-K/Q` + `8-K` (`4.01`, `4.02`, `5.02`, `2.02`) events. | `--alpaca`, `--refresh-market`, `--price-start 2016-01-01`, `--alpaca-requests-per-minute 180`, `--skip-ownership`, `--skip-events`, `--top-n 100`, `--ownership-top-n 25` |
| [../scripts/refresh_corporate_actions.py](../scripts/refresh_corporate_actions.py) | Fetch Alpaca corporate actions (holder actions for priced tickers, delistings and renames market-wide) and rebuild `total_return` and `listing_history` ([data model](data-models/corporate-actions.md)). Needs Alpaca keys. | `--source alpaca_sip`, `--start`, `--end`, `--requests-per-minute 180` |
| [../scripts/backfill_stooq_history.py](../scripts/backfill_stooq_history.py) | Ad hoc: add pre-2016 history from a manually downloaded Stooq archive to `daily_prices.parquet` as `stooq`/`unknown`, replacing earlier Stooq rows ([data model](data-models/market-data.md#stooq-history-ad-hoc)). Needs about 4 GiB of memory; no network access. | `--archive data/raw/stooq/d_us_txt.zip`, `--start 2007-01-01`, `--end 2015-12-31`, `--benchmarks-only` |

### Local-discovery scripts (not scheduled on the home lab)

These scripts live under [../scripts/](../scripts/) for local research and discovery; they are
**not** invoked by `scripts/run_schedule.py` or the promoted `stock-analysis:scheduled` image:

- `refresh_fred_data.py` & `refresh_market_regimes.py` — fetch raw FRED/ALFRED macro series and
  build `market_regimes.parquet` + `market_regime_daily.parquet` ([data model](data-models/market-regimes.md)).
- `refresh_form345_bulk.py` — download SEC quarterly Form 3/4/5 bulk archives and build
  `insider_transactions_harmonized.parquet` ([data model](data-models/ownership.md)).
- `run_regime_simulations.py` & `run_opportunistic_backtest.py` — local strategy backtest and
  portfolio-simulation runners.

## 3. Recommended Home-Lab Schedule

The home lab runs `daily --alpaca` Mon–Fri and `weekly --alpaca` on Sunday, both at 07:30
EET (00:30 EST, safely past New York midnight and Alpaca's 15-minute SIP delay), as systemd
timers on the Docker VM that start the job image (since 2026-12-07; units, runner script and
image tag are in the home-lab repository's `stock-analysis.md`). US prices for a Friday
arrive with the Sunday run; Monday's run adds SEC filings but no new trading day. The options
below are for running from a checkout instead.

### Option A — systemd timers (recommended on Linux)

Create `/etc/systemd/system/stock-analysis-daily.service`:

```ini
[Unit]
Description=Stock Analysis Daily Refresh
After=network-online.target

[Service]
Type=oneshot
User=YOUR_USER
WorkingDirectory=/path/to/stock_analysis
ExecStart=/path/to/stock_analysis/.venv/bin/python scripts/run_schedule.py daily
```

Create `/etc/systemd/system/stock-analysis-daily.timer`:

```ini
[Unit]
Description=Run Stock Analysis Daily Refresh (weekdays, after the US close and SEC nightly bulk)

[Timer]
OnCalendar=Mon..Fri 07:30:00
Persistent=true

[Install]
WantedBy=timers.target
```

Create `/etc/systemd/system/stock-analysis-weekly.service` (same as daily, passing `weekly`) and
`/etc/systemd/system/stock-analysis-weekly.timer` with `OnCalendar=Sun 07:30:00`.

Enable and inspect logs:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now stock-analysis-daily.timer stock-analysis-weekly.timer
journalctl -u stock-analysis-daily.service -n 50 --no-pager
```

### Option B — cron

```cron
# Mon-Fri 07:30 local time: daily fundamentals + watchlist + ownership/events
30 7 * * 1-5 cd /path/to/stock_analysis && .venv/bin/python scripts/run_schedule.py daily >> /tmp/stock_analysis_daily.log 2>&1

# Sun 07:30 local time: weekly company dimension + full refresh
30 7 * * 0 cd /path/to/stock_analysis && .venv/bin/python scripts/run_schedule.py weekly >> /tmp/stock_analysis_weekly.log 2>&1
```

## 4. Container deployment

The [../Dockerfile](../Dockerfile) packages the same scripts; see
[../container/README.md](../container/README.md) for the required mounts, permissions and
the mount/configuration checks performed by the entrypoint. Outputs are written to the mounted
data root (`data/`, `temp/`, EdgarTools storage), never to the image. The home-lab deployment
(dataset, Portainer build, resource limits, and current status) is documented in the
`home-lab` repository's `stock-analysis.md`.
