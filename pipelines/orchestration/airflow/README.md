# Airflow orchestration

Local Airflow 3.1.7 (CeleryExecutor, Postgres, Redis) ported from
`Bolivia-Real-Estate-ETL/Airflow`. The custom image (`Dockerfile`) adds
Playwright + Chromium, pandas, azure-storage-blob, dbt-core and dbt-snowflake.

## DAG `bolivia_real_estate_pipeline`

`dags/bolivia_real_estate_pipeline.py`, manual trigger only (`schedule=None`):

```text
scrape_c21 >> scrape_remax >> scrape_firmacasas >> scrape_alfa >> dbt_deps
  >> dbt_stg_c21__listings >> dbt_stg_remax__listings >> dbt_stg_firmacasas__listings
  >> dbt_stg_alfa__listings
```

Scrapers upload to Azure Blob when Azure credentials are present. dbt runs
with `DBT_TARGET=airflow`, so it uses the `AIRFLOW_SNOWFLAKE_*` variables.

## Configuration

- The whole repository is mounted at `/opt/bolivia-real-estate`.
- The project-root `.env` is passed both to Compose (`--env-file`, for
  `AIRFLOW_FERNET_KEY` / `AIRFLOW_UID`) and into the containers (`env_file`).
- Set `AIRFLOW_UID` in `.env` (Compose warns when it is missing; `50000`
  works on macOS).
- Scraper CSVs are written to the repository's `data/` folder through the
  mount, so they appear on the host as with local runs.
- Each task retries once after 5 minutes; the DAG has no schedule (manual
  trigger only).
- Example DAGs are disabled. `config/`, `logs/`, `plugins/` are created on
  first start and are git-ignored.

## Run (from this folder)

```bash
docker compose --env-file ../../../.env build
docker compose --env-file ../../../.env up airflow-init
docker compose --env-file ../../../.env up -d
docker compose --env-file ../../../.env exec airflow-apiserver airflow dags trigger bolivia_real_estate_pipeline
docker compose --env-file ../../../.env down
```

UI: http://localhost:8080 (default local user `airflow` / `airflow`;
change `_AIRFLOW_WWW_USER_PASSWORD` for anything beyond local use).
