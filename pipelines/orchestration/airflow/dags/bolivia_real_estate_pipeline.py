"""Bolivia real estate pipeline: scrape listings (Bronze) then build dbt staging models (Silver).

Ported from Bolivia-Real-Estate-ETL/Airflow/dags/run_scrapers_dag.py.

Runtime assumptions (see ../README.md):
- The repository is mounted at /opt/bolivia-real-estate (docker-compose.yaml).
- The project-root .env is injected into the containers. Scrapers read AZURE_*;
  dbt reads AIRFLOW_SNOWFLAKE_* through pipelines/dbt/profiles.yml (target "airflow").
"""

from __future__ import annotations

from datetime import datetime, timedelta

from airflow import DAG
from airflow.providers.standard.operators.bash import BashOperator

PROJECT_ROOT = "/opt/bolivia-real-estate"
BRONZE_DIR = "pipelines/ingestion/bronze"
DBT_DIR = "pipelines/dbt"

DEFAULT_ENV = {
    "PROJECT_ROOT": PROJECT_ROOT,
    "PYTHONUNBUFFERED": "1",
    "PLAYWRIGHT_BROWSERS_PATH": "/ms-playwright",
    "DBT_TARGET": "airflow",
}

SCRAPERS = {
    "c21": "run_c21.py",
    "remax": "run_remax.py",
    "firmacasas": "run_firmacasas.py",
    "alfa": "run_alfa.py",
}

DBT_MODELS = {
    "c21": "stg_c21__listings",
    "remax": "stg_remax__listings",
    "firmacasas": "stg_firmacasas__listings",
    "alfa": "stg_alfa__listings",
}


def _scraper_command(script_name: str) -> str:
    # Upload to Azure Blob only when Azure credentials are present in the environment.
    return f"""
set -euo pipefail
cd "$PROJECT_ROOT"
upload_flag=""
if [[ -n "${{AZURE_STORAGE_CONNECTION_STRING:-}}" || -n "${{AZURE_STORAGE_CONTAINER_SAS_URL:-}}" || ( -n "${{AZURE_STORAGE_ACCOUNT_URL:-}}" && -n "${{AZURE_STORAGE_SAS_TOKEN:-}}" ) ]]; then
    upload_flag=" --upload-azure"
fi
python {BRONZE_DIR}/{script_name} --format csv${{upload_flag}}
""".strip()


def _dbt_command(args: str) -> str:
    return f"""
set -euo pipefail
cd "$PROJECT_ROOT"
dbt {args} --project-dir {DBT_DIR} --profiles-dir {DBT_DIR}
""".strip()


with DAG(
    dag_id="bolivia_real_estate_pipeline",
    description="Scrape C21, RE/MAX, Firmacasas and ALFA listings, then build dbt staging models",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    default_args={
        "owner": "bolivia_real_estate",
        "depends_on_past": False,
        "retries": 1,
        "retry_delay": timedelta(minutes=5),
    },
    tags=["bolivia", "real_estate", "scrapers", "dbt"],
) as dag:
    scrape_tasks = [
        BashOperator(
            task_id=f"scrape_{source}",
            bash_command=_scraper_command(script),
            env=DEFAULT_ENV,
            append_env=True,
        )
        for source, script in SCRAPERS.items()
    ]

    dbt_deps = BashOperator(
        task_id="dbt_deps",
        bash_command=_dbt_command("deps"),
        env=DEFAULT_ENV,
        append_env=True,
    )

    dbt_tasks = [
        BashOperator(
            task_id=f"dbt_{model}",
            bash_command=_dbt_command(f"run --select {model}"),
            env=DEFAULT_ENV,
            append_env=True,
        )
        for model in DBT_MODELS.values()
    ]

    # Same sequential order as the previous project.
    chain_tasks = [*scrape_tasks, dbt_deps, *dbt_tasks]
    for upstream, downstream in zip(chain_tasks, chain_tasks[1:]):
        upstream >> downstream
