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
```

Shell environment variables always take precedence over `.env`.

## 2. Entry Points

Scripts stage and replace individual output files and are safe to rerun. A refresh that
writes multiple files is not an atomic transaction across those files.

### Top-level scheduler (`scripts/run_schedule.py`)

```bash
# Daily (Tue–Sat ~07:00 EET): companyfacts.zip + fundamentals + watchlist + ownership + 8-K/NT events
.venv/bin/python scripts/run_schedule.py daily

# Daily with Alpaca incremental IEX bars for provisional watchlist tickers, then corporate
# actions, total returns and listing history (scripts/refresh_corporate_actions.py)
.venv/bin/python scripts/run_schedule.py daily --alpaca

# Weekly (Sun ~07:00 EET): bulk submissions + companies dimension + full daily flow
.venv/bin/python scripts/run_schedule.py weekly

# Resume a failed run from a specific step without re-downloading
.venv/bin/python scripts/run_schedule.py weekly --no-download --from fundamentals
```

`run_schedule.py` holds an exclusive non-blocking `flock` lock (`/tmp/stock_analysis_refresh.lock`)
so overlapping runs exit cleanly instead of colliding, and writes a structured summary to
`data/modelled/run_status.json` (status, per-step durations, watchlist additions/removals, and
recent forensic filing events).

Market-model refresh uses the latest validated local SIP snapshot when present, preserving
older Stooq history. **It does not refresh SIP from Alpaca.** The `--alpaca` option fetches
IEX for the provisional watchlist only; those bars are not the SIP source used by the
preferred model. To rebuild the market models and watchlist from local data without SEC
ownership/event requests:

```bash
.venv/bin/python scripts/refresh_watchlist.py --refresh-market --skip-ownership --skip-events
```

The latest reference date and per-company relative-staleness flag do not establish that
the whole SIP snapshot is current.

**Fresh data root without Stooq or SIP history:** the default `preferred` market path requires
classified primary Stooq series and fails without them. Select the Alpaca IEX series
explicitly instead; the first run backfills from 2020-01-01 for the current watchlist tickers:

```bash
.venv/bin/python scripts/refresh_watchlist.py --alpaca --source alpaca_iex --adjustment all --skip-ownership --skip-events
```

Requests are paced to `--alpaca-requests-per-minute` (default 180) in addition to bounded
HTTP 429 retries. Only watchlist tickers are fetched, so QVM's value/momentum inputs exist
only for names that were already on a watchlist: the market universe is partial and grows
as the watchlist changes. IEX is a single exchange: its volume understates consolidated
volume, so the watchlist's median-dollar-volume floor is too strict on this source, and its
history starts in July 2020. OTC tickers return no IEX bars.

### Individual step scripts

| Script | Purpose | Common flags |
|---|---|---|
| [../scripts/refresh_companies.py](../scripts/refresh_companies.py) | Rebuild `companies.parquet` from local SEC submissions. | `--download` (pulls bulk `submissions.zip`) |
| [../scripts/refresh_fundamentals.py](../scripts/refresh_fundamentals.py) | Extract bulk `basics`, `quality_features`, and `red_flags` from `companyfacts/`. | `--download` (pulls `companyfacts.zip` + reference only), `--cik 0000789019` (repeatable per-CIK refresh), `--workers 4` |
| [../scripts/refresh_watchlist.py](../scripts/refresh_watchlist.py) | Publish `watchlist.parquet`, optional market snapshot refresh, Form 4 / 13D / 13G ownership, and `NT 10-K/Q` + `8-K` (`4.01`, `4.02`, `5.02`, `2.02`) events. | `--refresh-market`, `--alpaca`, `--skip-ownership`, `--skip-events`, `--top-n 100`, `--ownership-top-n 25` |
| [../scripts/refresh_corporate_actions.py](../scripts/refresh_corporate_actions.py) | Fetch Alpaca corporate actions (holder actions for priced tickers, delistings and renames market-wide) and rebuild `total_return` and `listing_history` ([data model](data-models/corporate-actions.md)). Needs Alpaca keys. | `--source alpaca_iex`, `--start`, `--end`, `--requests-per-minute 180` |

## 3. Recommended Home-Lab Schedule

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
Description=Run Stock Analysis Daily Refresh (Tue-Sat after US close + SEC nightly bulk)

[Timer]
OnCalendar=Tue..Sat 07:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

Create `/etc/systemd/system/stock-analysis-weekly.service` (same as daily, passing `weekly`) and
`/etc/systemd/system/stock-analysis-weekly.timer` with `OnCalendar=Sun 07:00:00`.

Enable and inspect logs:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now stock-analysis-daily.timer stock-analysis-weekly.timer
journalctl -u stock-analysis-daily.service -n 50 --no-pager
```

### Option B — cron

```cron
# Tue-Sat 07:00 local time: daily fundamentals + watchlist + ownership/events
0 7 * * 2-6 cd /path/to/stock_analysis && .venv/bin/python scripts/run_schedule.py daily >> /tmp/stock_analysis_daily.log 2>&1

# Sun 07:00 local time: weekly company dimension + full refresh
0 7 * * 0 cd /path/to/stock_analysis && .venv/bin/python scripts/run_schedule.py weekly >> /tmp/stock_analysis_weekly.log 2>&1
```

## 4. Container deployment

The [../Dockerfile](../Dockerfile) packages the same scripts; see
[../container/README.md](../container/README.md) for the required mounts, permissions and
the mount/configuration checks performed by the entrypoint. Outputs are written to the mounted
data root (`data/`, `temp/`, EdgarTools storage), never to the image. The home-lab deployment
(dataset, Portainer build, resource limits, and current status) is documented in the
`home-lab` repository's `stock-analysis.md`.
