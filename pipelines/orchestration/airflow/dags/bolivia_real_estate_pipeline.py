"""Bolivia real estate pipeline: scrape listings (Bronze) and upload them to Azure Blob.

Ported from Bolivia-Real-Estate-ETL/Airflow/dags/run_scrapers_dag.py.

Runtime assumptions (see ../README.md):
- The repository is mounted at /opt/bolivia-real-estate (docker-compose.yaml).
- The project-root .env is injected into the containers. Scrapers read AZURE_*.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from airflow import DAG
from airflow.providers.standard.operators.bash import BashOperator

PROJECT_ROOT = "/opt/bolivia-real-estate"
BRONZE_DIR = "pipelines/ingestion/bronze"

DEFAULT_ENV = {
    "PROJECT_ROOT": PROJECT_ROOT,
    "PYTHONUNBUFFERED": "1",
    "PLAYWRIGHT_BROWSERS_PATH": "/ms-playwright",
}

SCRAPERS = {
    "c21": "run_c21.py",
    "remax": "run_remax.py",
    "firmacasas": "run_firmacasas.py",
    "alfa": "run_alfa.py",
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
python {BRONZE_DIR}/{script_name} --format parquet${{upload_flag}}
""".strip()


with DAG(
    dag_id="bolivia_real_estate_pipeline",
    description="Scrape C21, RE/MAX, Firmacasas and ALFA listings and upload them to Azure Blob",
    start_date=datetime(2026, 1, 1),
    schedule=None,
    catchup=False,
    default_args={
        "owner": "bolivia_real_estate",
        "depends_on_past": False,
        "retries": 1,
        "retry_delay": timedelta(minutes=5),
    },
    tags=["bolivia", "real_estate", "scrapers"],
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

    # Same sequential order as the previous project.
    for upstream, downstream in zip(scrape_tasks, scrape_tasks[1:]):
        upstream >> downstream
