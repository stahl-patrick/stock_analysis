# Container image

The [Dockerfile](../Dockerfile) has two targets built on a shared base:

| Target | Build | Purpose |
|---|---|---|
| `jobs` (default) | `docker build .` | Runs the home-lab refresh scripts (see [../docs/homelab-schedule.md](../docs/homelab-schedule.md)) unattended, writing to a mounted data root instead of the repository. |
| `app` | `docker build --target app .` | Serves the read-only Streamlit dashboard ([../docs/dashboard.md](../docs/dashboard.md)) on port 8501 with a health check at `/_stcore/health`. It reads `STOCK_ANALYSIS_DATA_DIR` (default `/srv/stock-analysis/data/modelled`); mount the data read-only and give it a writable `/tmp` (its `HOME`). |

The sections below describe the `jobs` target.

## Layout inside the container

| Path | Purpose |
|---|---|
| `/srv/stock-analysis` | **Required mount** (`STOCK_ANALYSIS_ROOT`). The entrypoint refuses to start (exit 70) unless it is a mount point, and (exit 71) unless its filesystem type matches `STOCK_ANALYSIS_REQUIRED_FSTYPE` when that is set. |
| `/srv/stock-analysis/{data,temp}` | Targets of the `/app/data` and `/app/temp` symlinks, so the scripts' project-relative outputs land on the mount. |
| `/srv/stock-analysis/edgar` | EdgarTools local storage (`EDGAR_LOCAL_STORAGE_PATH`). |
| `/srv/stock-analysis/{home,tmp}` | `HOME` and `TMPDIR`; bulk SEC archives are staged here rather than on the container's root filesystem. |
| `/run/stock-analysis-config/.env` | Read-only configuration mount; `/app/.env` links to it. The entrypoint exits 72 if it is unreadable. |

The image runs as UID 10001. The data root and its subdirectories must be writable by that
UID, and `.env` readable by it. Configuration is never copied into the image.

## Dependencies

[constraints.txt](constraints.txt) pins the versions of the development `.venv` in which the
offline test suite passed (`pip freeze --exclude-editable`, including the `app` and `dev`
extras). A constraints file only pins packages that are actually
installed, so development-only entries are harmless. Regenerate it after dependency upgrades
and a passing test run.

The image uses the default Polars runtime, which requires a CPU with AVX2/FMA. The home-lab
Docker VM uses the `host` CPU type for this. On a virtual CPU without those instructions (such as
Proxmox's `x86-64-v2-AES`), Polars crashes with an illegal instruction (exit 132); add
`polars-runtime-compat` to the `pip install` in the [Dockerfile](../Dockerfile) for such a host.

## Running

The entrypoint verifies the mount and configuration, then runs `python` with the container
arguments; the default command is `scripts/run_schedule.py daily`. Examples:

```text
scripts/run_schedule.py weekly --skip-market --workers 2
scripts/refresh_watchlist.py --alpaca --source alpaca_iex --adjustment all --skip-ownership --skip-events
```

Use a read-only root filesystem with a small `/tmp` tmpfs (the scheduler's lock file), drop
all capabilities, and set memory/CPU limits. The home-lab deployment is documented in the
`home-lab` repository (`stock-analysis.md`).
