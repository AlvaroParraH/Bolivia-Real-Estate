# Technical guide

Everything needed to set up, run and find your way around the project. For what
the project is and why it exists, see the [main README](../README.md).

## Project context

| | |
|---|---|
| Domain | Real estate (Bolivia) |
| Owner | Personal project |
| Data sensitivity | Contains personal data at the source (agent names/phones); scrapers drop it except Firmacasas `AGENT_NAME`/`AGENT_PHONE` in Bronze |
| Consumers | Personal analysis |
| Environment | dev |
| Sources | C21, RE/MAX and ALFA (web scraping), Firmacasas (public API), C21 listing details (per-listing JSON) |

Decisions and open issues: [project-profile.md](project-profile.md).

## Architecture

```text
C21 / RE/MAX (Playwright)  ┐
ALFA (HTTP, HTML)          ┤
Firmacasas (public API)    ┤
C21 listing details (JSON) ┴─> Parquet ─> Azure Blob <source>/<batch>/
                                               │
                                     COPY INTO │ (REAL_ESTATE_DEV_INGESTOR)
                                               ▼
                       Snowflake BOLIVIA_REAL_ESTATE.BRONZE.RAW_*  (append-only, as scraped)
                                               │
                                dbt Project on │ Snowflake (REAL_ESTATE_DEV_TRANSFORMER)
                                               ▼
                       SILVER stg_<source>__listings, stg_c21__listing_details  (cleaned views)
                                               ▼
                       GOLD (planned): monthly exit rate, price per m² by area, listing counts
```

- Listing scrapers check completeness (±5% of the total the site reports) and
  upload only when it passes.
- The C21 detail runner fetches each listing **once**; its to-do list is the
  C21 listing ids in Bronze without a details row.
- Sources: https://c21.com.bo, https://remax.bo, https://firmacasas.com, https://alfa.bo.

## Repository layout

| Path | Contents |
|---|---|
| `pipelines/ingestion/bronze/` | Scrapers and runners ([README](../pipelines/ingestion/bronze/README.md)) |
| `pipelines/dbt/` | dbt project for Silver and Gold, run as a dbt Project on Snowflake ([README](../pipelines/dbt/README.md)) |
| `pipelines/orchestration/airflow/` | Local Airflow (Docker) and the pipeline DAG ([README](../pipelines/orchestration/airflow/README.md)) |
| `infra/snowflake/governance/` | Roles, grants and setup SQL (ingestor, transformer, MCP server) |
| `infra/snowflake/migrations/` | Snowflake objects by layer and type ([README](../infra/snowflake/migrations/README.md)) |
| `tests/` | Python unit tests ([README](../tests/README.md)) |
| `docs/` | This guide and the project profile |
| `logs/` | Run log (git-ignored). Scraped files are not stored locally; they go to Azure Blob |
| `pyproject.toml`, `uv.lock` | Python dependencies (managed with uv) |
| `.env.example` | Names of all environment variables; copy to `.env` |

## Prerequisites

- Python 3.11+ (the project `.venv` uses 3.12) and [uv](https://docs.astral.sh/uv/)
- An Azure Storage container, for uploads
- Snowflake CLI (`snow`) with a named connection, for loads, dbt deploys and the C21 detail to-do list
- Docker, for the local Airflow stack (optional)

## Setup

```bash
cp .env.example .env          # then fill in values (never commit .env)
uv sync                       # install Python dependencies into .venv
uv run playwright install chromium
```

Azure and Airflow settings are read from `.env`. Load it per command with
`uv run --env-file .env ...` rather than exporting it globally.

Do **not** put generic `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_PASSWORD`,
`SNOWFLAKE_AUTHENTICATOR`, `SNOWFLAKE_ROLE`, … variables in `.env` or your
shell: the Snowflake CLI applies them on top of every connection, which forces
password + MFA on each command. Use a named CLI connection (browser sign-in,
token cached in the OS keychain) instead.

## Run

### Scrapers

```bash
# Scrape, check completeness (±5%), upload to Azure Blob only if it passes.
# Local test without upload: add --limit 25 --no-upload --output /tmp/test
uv run --env-file .env pipelines/ingestion/bronze/run_c21.py
uv run --env-file .env pipelines/ingestion/bronze/run_remax.py
uv run --env-file .env pipelines/ingestion/bronze/run_firmacasas.py
uv run --env-file .env pipelines/ingestion/bronze/run_alfa.py

# C21 listing details, once per new listing (needs Snowflake for the to-do list)
uv run --env-file .env pipelines/ingestion/bronze/run_c21_details.py
```

Options, output layout and data notes: [Bronze README](../pipelines/ingestion/bronze/README.md).

### Load into Bronze

```bash
snow sql -c <connection> --role REAL_ESTATE_DEV_INGESTOR \
  -f infra/snowflake/migrations/bronze/pipelines/load_bronze_listings.sql
```

Idempotent: files already loaded are skipped.

### Build Silver (dbt on Snowflake)

Deploy and build commands are in the [dbt README](../pipelines/dbt/README.md).
Local checks without a connection:

```bash
uv run dbt parse --use-v2-parser --project-dir pipelines/dbt --profiles-dir pipelines/dbt
uv run sqlfluff lint pipelines/dbt/models pipelines/dbt/macros
```

### Tests

```bash
uv run python -m unittest discover -s tests
```

### Airflow

See [pipelines/orchestration/airflow/README.md](../pipelines/orchestration/airflow/README.md).

## Status

| Area | State |
|---|---|
| Scrapers | Working; two full scrapes so far (2026-12-14 and 2026-12-23) |
| C21 listing details | Scraper and Bronze table done (2026-12-26); first full run in progress |
| Bronze | Loaded by COPY INTO from Azure Blob |
| Silver | Staging models for all four sources plus C21 details |
| Silver intermediate, Gold | Planned: listing history across scrapes, monthly exit rate, price per m² by area |
| Airflow | Ported, not yet started in this project (set `AIRFLOW_UID` in `.env`) |
| Tests | Python unit tests for scrapers, completeness checks and C21 details |
