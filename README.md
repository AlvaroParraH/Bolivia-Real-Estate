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
| `pipelines/dbt/` | dbt project: Silver staging models, profile ([README](pipelines/dbt/README.md)) |
| `pipelines/orchestration/airflow/` | Local Airflow (Docker) and the pipeline DAG ([README](pipelines/orchestration/airflow/README.md)) |
| `infra/snowflake/governance/` | Roles, grants, ownership SQL (empty so far) |
| `infra/snowflake/migrations/` | Non-dbt Snowflake objects by layer and type ([README](infra/snowflake/migrations/README.md)) |
| `tests/` | Python unit tests ([README](tests/README.md)) |
| `docs/project-profile.md` | Project context, decisions and open issues |
| `data/`, `logs/` | Scraper output and run log (git-ignored, created on first run) |
| `pyproject.toml`, `uv.lock` | Python dependencies (managed with uv) |
| `.env.example` | Names of all environment variables; copy to `.env` |

## Pipeline

```text
C21 / RE/MAX (Playwright)  ┐
ALFA (HTTP, HTML)          ┤
Firmacasas (public API)    ┴─> CSV data/<batch>/ ─> Azure Blob <source>/<batch>/
   ─> Snowflake external stage ─> dbt stg_<source>__listings (tables)
```

Sources: https://c21.com.bo, https://remax.bo, https://firmacasas.com, https://alfa.bo.

## Prerequisites

- Python 3.11+ (project `.venv` uses 3.12) and [uv](https://docs.astral.sh/uv/)
- Docker, for the local Airflow stack
- Snowflake CLI (`snow`), optional, for ad-hoc access
- An Azure Storage container and a Snowflake account with the objects listed
  in `pipelines/dbt/README.md`

## Setup

```bash
cp .env.example .env          # then fill in values (never commit .env)
uv sync                       # install Python dependencies into .venv
uv run playwright install chromium
```

All connection settings (Azure, Snowflake for dbt, Airflow) are read from
`.env`. Load it per command with `uv run --env-file .env ...` rather than
exporting it globally: exported `SNOWFLAKE_*` variables override Snowflake CLI
connection profiles.

## Run locally

```bash
# Scrapers (write to data/<YYYYMMDD_HHMMSS>/; add --upload-azure to upload)
uv run --env-file .env pipelines/ingestion/bronze/run_c21.py --format csv
uv run --env-file .env pipelines/ingestion/bronze/run_remax.py --format csv
uv run --env-file .env pipelines/ingestion/bronze/run_firmacasas.py --format csv
uv run --env-file .env pipelines/ingestion/bronze/run_alfa.py --format csv

# dbt (target "dev"); running dbt creates/replaces tables in Snowflake
uv run --env-file .env dbt deps  --project-dir pipelines/dbt --profiles-dir pipelines/dbt
uv run --env-file .env dbt debug --project-dir pipelines/dbt --profiles-dir pipelines/dbt
uv run --env-file .env dbt run   --project-dir pipelines/dbt --profiles-dir pipelines/dbt --select tag:real_estate
```

Airflow: see `pipelines/orchestration/airflow/README.md`.

## Status and known issues

- Scrapers: working locally (first full run 2026-12-12: 6,533 listings).
- dbt: not yet run in the current Snowflake account. `dbt debug` fails until
  `.env` has a role granted to `DBT_SNOWFLAKE_USER` and the real-estate
  database/schema; the external stage, file format and storage integration
  must also be created (see `pipelines/dbt/README.md`).
- Airflow: ported, not yet started in this project; set `AIRFLOW_UID` in `.env`.
- Tests: C21 completeness validator only; no dbt tests, intermediate or Gold models yet.

See `docs/project-profile.md` for decisions and open items.
