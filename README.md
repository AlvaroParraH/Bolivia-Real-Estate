# bolivia_real_estate

Collect and analyze Bolivian real estate listings and prices

## Project context

- **Domain:** real_estate
- **Owner/team:** Personal project
- **Data sensitivity:** personal_data (Firmacasas agent name/phone)
- **Primary consumers:** Personal analysis
- **Initial environment:** dev
- **Primary sources:** C21, RE/MAX and ALFA (web scraping), Firmacasas (public API)

## Project layout

| Path | Contents |
|---|---|
| `pipelines/ingestion/bronze/` | Scrapers and runners ([README](pipelines/ingestion/bronze/README.md)) |
| `pipelines/dbt/models/silver/{staging,intermediate}/`, `pipelines/dbt/models/gold/marts/` | Silver and Gold layer folders from the original scaffold; empty for now (no transformation tool chosen) |
| `pipelines/orchestration/airflow/` | Local Airflow (Docker) and the pipeline DAG ([README](pipelines/orchestration/airflow/README.md)) |
| `infra/snowflake/governance/` | Roles, grants, ownership SQL (empty so far) |
| `infra/snowflake/migrations/` | Snowflake objects by layer and type ([README](infra/snowflake/migrations/README.md)) |
| `tests/` | Python unit tests ([README](tests/README.md)) |
| `docs/project-profile.md` | Project context, decisions and open issues |
| `logs/` | Run log (git-ignored). Scraped files are not stored locally; they go to Azure Blob |
| `pyproject.toml`, `uv.lock` | Python dependencies (managed with uv) |
| `.env.example` | Names of all environment variables; copy to `.env` |

## Pipeline

```text
C21 / RE/MAX (Playwright)  ┐
ALFA (HTTP, HTML)          ┤
Firmacasas (public API)    ┴─> Parquet (temp) ─> ±5% check ─> Azure Blob <source>/<batch>/
```

Sources: https://c21.com.bo, https://remax.bo, https://firmacasas.com, https://alfa.bo.

## Prerequisites

- Python 3.11+ (project `.venv` uses 3.12) and [uv](https://docs.astral.sh/uv/)
- Docker, for the local Airflow stack
- Snowflake CLI (`snow`), optional, for ad-hoc access
- An Azure Storage container, for uploads

## Setup

```bash
cp .env.example .env          # then fill in values (never commit .env)
uv sync                       # install Python dependencies into .venv
uv run playwright install chromium
```

All connection settings (Azure, Airflow) are read from `.env`. Load it per
command with `uv run --env-file .env ...` rather than exporting it globally.

## Run locally

```bash
# Scrapers: scrape, check completeness (±5%), upload to Azure Blob only if it passes.
# Local test without upload: add --limit 25 --no-upload --output /tmp/test
uv run --env-file .env pipelines/ingestion/bronze/run_c21.py
uv run --env-file .env pipelines/ingestion/bronze/run_remax.py
uv run --env-file .env pipelines/ingestion/bronze/run_firmacasas.py
uv run --env-file .env pipelines/ingestion/bronze/run_alfa.py
```

Airflow: see `pipelines/orchestration/airflow/README.md`.

## Status and known issues

- Scrapers: working locally (first full run 2026-12-12: 6,533 listings).
- Transformation layer: none yet. The dbt staging models were removed on
  2026-12-14; the pipeline currently ends at the Parquet files in Azure Blob.
- Airflow: ported, not yet started in this project; set `AIRFLOW_UID` in `.env`.
- Tests: Python unit tests for the scrapers and completeness checks (`tests/`).

See `docs/project-profile.md` for decisions and open items.
