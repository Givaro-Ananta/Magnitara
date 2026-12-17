"""Magnitara Airflow DAG: Batch archive validation, classification, Parquet export, and PostGIS load."""

from __future__ import annotations

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.bash import BashOperator

DEFAULT_ARGS = {
    "owner": "magnitara",
    "depends_on_past": False,
    "retries": 2,
    "retry_delay": timedelta(minutes=2),
}

with DAG(
    dag_id="magnitara_batch_archive_pipeline",
    description="Backfill & reconciliation pipeline for Magnitara USGS 2006-2026 catalog",
    default_args=DEFAULT_ARGS,
    start_date=datetime(2026, 1, 1),
    schedule=None,  # manual / triggered backfill & reconciliation
    catchup=False,
    tags=["magnitara", "usgs", "batch", "postgis"],
) as dag:
    verify_reference_polygons = BashOperator(
        task_id="verify_reference_polygons",
        bash_command=(
            "test -f /opt/magnitara/data/reference/gadm41_nusantara_v1.gpkg "
            "&& test -f /opt/magnitara/data/manifests/gadm41_reference_v1.json"
        ),
    )

    freeze_usgs_snapshot = BashOperator(
        task_id="freeze_usgs_snapshot",
        bash_command=(
            "if [ ! -f /opt/magnitara/data/manifests/usgs_snapshot_v1.json ]; then "
            "python3 /opt/magnitara/pipeline/batch/freeze_usgs_snapshot.py; "
            "else echo 'Frozen snapshot manifest already present; skipping overwrite.'; fi"
        ),
    )

    classify_archive = BashOperator(
        task_id="classify_archive_events",
        bash_command="python3 /opt/magnitara/pipeline/geo/classify_events.py",
    )

    load_postgis = BashOperator(
        task_id="load_postgis_and_verify_parity",
        bash_command=(
            "python3 /opt/magnitara/pipeline/batch/load_postgis.py "
            "--dsn \"$DATABASE_URL\" --verify-parity-limit 500"
        ),
    )

    verify_reference_polygons >> freeze_usgs_snapshot >> classify_archive >> load_postgis
