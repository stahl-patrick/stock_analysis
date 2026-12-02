FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STOCK_ANALYSIS_ROOT=/srv/stock-analysis \
    EDGAR_LOCAL_STORAGE_PATH=/srv/stock-analysis/edgar \
    HOME=/srv/stock-analysis/home \
    TMPDIR=/srv/stock-analysis/tmp

WORKDIR /app

COPY container/constraints.txt container/constraints.txt
COPY pyproject.toml README.md ./
COPY src src
# The Docker VM's virtual CPU (x86-64-v2) lacks AVX/AVX2/FMA, which the default Polars
# runtime requires; the compat runtime takes precedence when installed.
RUN pip install --constraint container/constraints.txt . polars-runtime-compat

COPY scripts scripts
COPY container/entrypoint.sh container/entrypoint.sh

# The scripts resolve data/, temp/ and .env relative to the project root; point them
# at the mounted dataset and the read-only configuration directory.
RUN useradd --uid 10001 --no-create-home --home-dir /srv/stock-analysis/home app \
    && ln -s /srv/stock-analysis/data /app/data \
    && ln -s /srv/stock-analysis/temp /app/temp \
    && ln -s /run/stock-analysis-config/.env /app/.env \
    && chmod 0555 container/entrypoint.sh

USER 10001
ENTRYPOINT ["/app/container/entrypoint.sh"]
CMD ["scripts/run_schedule.py", "daily"]
