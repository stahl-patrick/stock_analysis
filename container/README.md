# Container image

Runs the home-lab refresh scripts (see [../docs/homelab-schedule.md](../docs/homelab-schedule.md))
unattended on the Docker host, writing to a mounted data root instead of the repository.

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

[constraints.txt](constraints.txt) pins the runtime versions the offline test suite passed
against (`pip freeze` of the development `.venv`, without development-only packages). Regenerate
it after dependency upgrades and a passing test run.

The image also installs `polars-runtime-compat`. The home-lab Docker VM's virtual CPU type does
not expose AVX/AVX2/FMA, and the default Polars runtime then crashes with an illegal instruction
(exit 132). The compatibility runtime is slower; it can be dropped if the VM exposes the host CPU.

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
