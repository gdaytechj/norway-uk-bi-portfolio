from datetime import datetime, timedelta
from airflow.sdk import DAG
from airflow.providers.standard.operators.bash import BashOperator

PROJECT_DIR = "/mnt/c/Users/jessf/Documents/norway-uk-bi-portfolio"
PYTHON_BIN = "/home/underpins/airflow_venv/bin/python"

default_args = {
    "owner": "underpins-data-eng",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="underpins_norway_uk_energy_pipeline",
    default_args=default_args,
    description="12-hourly ETL pipeline: UK Grid/NSL, UK Spot Prices, Norway SSB & Underpins Internal Load",
    schedule="0 */12 * * *",
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,
    tags=["underpins", "production", "norway-uk", "etl"],
) as dag:

    ingest_uk_grid = BashOperator(
        task_id="ingest_uk_grid_and_nsl",
        bash_command=f"cd {PROJECT_DIR} && {PYTHON_BIN} scripts/ingest_uk_grid.py",
    )

    ingest_uk_prices = BashOperator(
        task_id="ingest_uk_wholesale_prices",
        bash_command=f"cd {PROJECT_DIR} && {PYTHON_BIN} scripts/ingest_uk_prices.py",
    )

    ingest_norway_ssb = BashOperator(
        task_id="ingest_norway_ssb_generation",
        bash_command=f"cd {PROJECT_DIR} && {PYTHON_BIN} scripts/ingest_norway_ssb.py",
    )

    sync_internal_load = BashOperator(
        task_id="sync_underpins_internal_load",
        bash_command=f"cd {PROJECT_DIR} && {PYTHON_BIN} scripts/generate_underpins_data.py",
    )

    [ingest_uk_grid, ingest_uk_prices, ingest_norway_ssb] >> sync_internal_load
