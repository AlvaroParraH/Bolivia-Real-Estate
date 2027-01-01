# Airflow orchestration

Local Airflow 3.1.7 (CeleryExecutor, Postgres, Redis) ported from
`Bolivia-Real-Estate-ETL/Airflow`. The custom image (`Dockerfile`) adds
Playwright + Chromium, azure-storage-blob and pyarrow.

## DAG `bolivia_real_estate_pipeline`

`dags/bolivia_real_estate_pipeline.py`, manual trigger only (`schedule=None`):

```text
scrape_c21 >> scrape_remax >> scrape_firmacasas >> scrape_alfa
```

Scrapers upload to Azure Blob when Azure credentials are present. The DAG does
not run the listing-detail runners, the Bronze load or dbt; for the
whole weekly update use [run_weekly.py](../run_weekly.py) instead
(see the [technical guide](../../../docs/technical-guide.md#weekly-update-everything-in-order)).

## Configuration

- The whole repository is mounted at `/opt/bolivia-real-estate`.
- The project-root `.env` is passed both to Compose (`--env-file`, for
  `AIRFLOW_FERNET_KEY` / `AIRFLOW_UID`) and into the containers (`env_file`).
- Set `AIRFLOW_UID` in `.env` (Compose warns when it is missing; `50000`
  works on macOS).
- Scraper files are written to a temporary folder inside the container and
  uploaded to Azure Blob only when the ±5% completeness check passes; nothing
  is kept in `data/`. A failed check or missing Azure settings fails the task.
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
