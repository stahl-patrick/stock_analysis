FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY container/constraints.txt container/constraints.txt
COPY pyproject.toml README.md ./
COPY src src
# The Docker VM's virtual CPU (x86-64-v2) lacks AVX/AVX2/FMA, which the default Polars
# runtime requires; the compat runtime takes precedence when installed.
RUN pip install --constraint container/constraints.txt . polars-runtime-compat \
    && useradd --uid 10001 --no-create-home --home-dir /nonexistent app


# Read-only Streamlit dashboard: build with `--target app`.
FROM base AS app

RUN pip install --constraint container/constraints.txt streamlit
COPY .streamlit .streamlit
COPY app app

ENV HOME=/tmp \
    STOCK_ANALYSIS_DATA_DIR=/srv/stock-analysis/data/modelled

USER 10001
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"]
ENTRYPOINT ["streamlit", "run", "app/Home.py", "--server.address=0.0.0.0"]


# Refresh jobs (default target).
FROM base AS jobs

ENV STOCK_ANALYSIS_ROOT=/srv/stock-analysis \
    EDGAR_LOCAL_STORAGE_PATH=/srv/stock-analysis/edgar \
    HOME=/srv/stock-analysis/home \
    TMPDIR=/srv/stock-analysis/tmp

COPY scripts scripts
COPY container/entrypoint.sh container/entrypoint.sh

# The scripts resolve data/, temp/ and .env relative to the project root; point them
# at the mounted dataset and the read-only configuration directory.
RUN ln -s /srv/stock-analysis/data /app/data \
    && ln -s /srv/stock-analysis/temp /app/temp \
    && ln -s /run/stock-analysis-config/.env /app/.env \
    && chmod 0555 container/entrypoint.sh

USER 10001
ENTRYPOINT ["/app/container/entrypoint.sh"]
CMD ["scripts/run_schedule.py", "daily"]
