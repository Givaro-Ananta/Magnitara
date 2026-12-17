"""Batch runner for Magnitara ST-DBSCAN sensitivity experiment & PostGIS load.

Reads active filter-eligible events from PostGIS (`public.events_current` and
optionally `replay.events_current`), executes the 3 parameter sensitivity
profiles (`tight`, `standard`, `broad`), writes results idempotently to
`{schema}.st_dbscan_*`, computes PostGIS convex hulls for map rendering, and
records a reproducible JSON experiment manifest.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from typing import Dict, List, Sequence

import psycopg2
from psycopg2.extras import execute_values

from pipeline.analytics.st_dbscan import (
    ALGORITHM_VERSION,
    DEFAULT_PROFILES,
    SeismicPoint,
    StDbscanProfile,
    StDbscanResult,
    run_st_dbscan,
    summarize_result_dict,
)

DEFAULT_DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql://magnitara:magnitara_dev_change_me@127.0.0.1:5432/magnitara",
)


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def fetch_events_from_db(conn, schema: str) -> List[SeismicPoint]:
    if schema not in ("public", "replay"):
        raise ValueError(f"Unsupported schema: {schema}")
    sql = f"""
        SELECT
            source,
            source_event_id,
            event_time_utc,
            lat,
            lon,
            magnitude,
            depth_km,
            region_group,
            nearest_island_group,
            source_attributes->>'place' AS place
        FROM {schema}.events_current
        WHERE filter_eligible = TRUE
          AND lat IS NOT NULL
          AND lon IS NOT NULL
        ORDER BY event_time_utc ASC, source ASC, source_event_id ASC
    """
    points: List[SeismicPoint] = []
    with conn.cursor() as cur:
        cur.execute(sql)
        for row in cur.fetchall():
            (
                source,
                event_id,
                ev_time,
                lat,
                lon,
                mag,
                depth,
                region_group,
                nearest_island,
                place,
            ) = row
            points.append(
                SeismicPoint(
                    source=source,
                    source_event_id=event_id,
                    event_time_utc=_format_utc(ev_time),
                    epoch_sec=ev_time.timestamp(),
                    lat=float(lat),
                    lon=float(lon),
                    magnitude=float(mag) if mag is not None else None,
                    depth_km=float(depth) if depth is not None else None,
                    region_group=region_group,
                    nearest_island_group=nearest_island,
                    place=place,
                )
            )
    return points


def persist_results_to_db(
    conn,
    schema: str,
    results: Sequence[StDbscanResult],
) -> None:
    if schema not in ("public", "replay"):
        raise ValueError(f"Unsupported schema: {schema}")

    with conn.cursor() as cur:
        for res in results:
            p = res.profile
            cur.execute(
                f"DELETE FROM {schema}.st_dbscan_runs WHERE profile_key = %s",
                (p.profile_key,),
            )
            cur.execute(
                f"""
                INSERT INTO {schema}.st_dbscan_runs (
                    profile_key, label, description, algorithm_version,
                    eps_km, eps_days, min_samples,
                    total_events, clustered_events, noise_events, cluster_count,
                    computed_at_utc
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                """,
                (
                    p.profile_key,
                    p.label,
                    p.description,
                    ALGORITHM_VERSION,
                    p.eps_km,
                    p.eps_days,
                    p.min_samples,
                    res.total_events,
                    res.clustered_events,
                    res.noise_events,
                    res.cluster_count,
                ),
            )

            cluster_rows = [
                (
                    p.profile_key,
                    c.cluster_id,
                    c.event_count,
                    c.core_count,
                    c.border_count,
                    c.start_time_utc,
                    c.end_time_utc,
                    c.duration_days,
                    c.centroid_lat,
                    c.centroid_lon,
                    c.radius_km,
                    c.max_magnitude,
                    c.median_magnitude,
                    c.median_depth_km,
                    c.peak_source,
                    c.peak_event_id,
                    c.peak_event_time_utc,
                    c.peak_place,
                    c.dominant_region_group,
                    c.dominant_nearest_island,
                    c.offshore_ratio,
                )
                for c in res.clusters
            ]
            if cluster_rows:
                execute_values(
                    cur,
                    f"""
                    INSERT INTO {schema}.st_dbscan_clusters (
                        profile_key, cluster_id, event_count, core_count, border_count,
                        start_time_utc, end_time_utc, duration_days,
                        centroid_lat, centroid_lon, radius_km,
                        max_magnitude, median_magnitude, median_depth_km,
                        peak_source, peak_event_id, peak_event_time_utc, peak_place,
                        dominant_region_group, dominant_nearest_island, offshore_ratio
                    ) VALUES %s
                    """,
                    cluster_rows,
                )

            member_rows = [
                (p.profile_key, m.source, m.source_event_id, m.cluster_id, m.is_core)
                for c in res.clusters
                for m in c.members
            ]
            if member_rows:
                execute_values(
                    cur,
                    f"""
                    INSERT INTO {schema}.st_dbscan_members (
                        profile_key, source, source_event_id, cluster_id, is_core
                    ) VALUES %s
                    """,
                    member_rows,
                    page_size=2000,
                )

            # Build PostGIS convex hull polygons (slightly buffered for collinear clusters) for map overlays.
            cur.execute(
                f"""
                UPDATE {schema}.st_dbscan_clusters c
                SET hull_geom = sub.hull
                FROM (
                    SELECT
                        m.profile_key,
                        m.cluster_id,
                        CASE
                            WHEN GeometryType(ST_ConvexHull(ST_Collect(e.geom))) = 'POLYGON'
                                THEN ST_Buffer(ST_ConvexHull(ST_Collect(e.geom))::geography, 8000)::geometry
                            ELSE ST_Buffer(ST_ConvexHull(ST_Collect(e.geom))::geography, 12000)::geometry
                        END AS hull
                    FROM {schema}.st_dbscan_members m
                    JOIN {schema}.events_current e
                      ON e.source = m.source
                     AND e.source_event_id = m.source_event_id
                    WHERE m.profile_key = %s
                    GROUP BY m.profile_key, m.cluster_id
                ) sub
                WHERE c.profile_key = sub.profile_key
                  AND c.cluster_id = sub.cluster_id
                """,
                (p.profile_key,),
            )
    conn.commit()


def run_experiment(
    database_url: str,
    schemas: Sequence[str] = ("public", "replay"),
    profiles: Sequence[StDbscanProfile] = DEFAULT_PROFILES,
    manifest_path: Path | None = None,
) -> dict:
    report: Dict[str, object] = {
        "experiment": "st_dbscan_spatiotemporal_sensitivity_v1",
        "algorithm_version": ALGORITHM_VERSION,
        "generated_at_utc": _format_utc(datetime.now(timezone.utc)),
        "disclaimer": (
            "Eksperimen eksploratif ST-DBSCAN (PRD §3.3) pada katalog USGS tercatat (M >= 4,5). "
            "Bukan prediksi gempa, bukan klasifikasi gempa susulan resmi, dan bukan tingkat bahaya."
        ),
        "namespaces": {},
    }

    conn = psycopg2.connect(database_url)
    try:
        for schema in schemas:
            points = fetch_events_from_db(conn, schema)
            ns_results: List[StDbscanResult] = []
            ns_summaries: List[dict] = []
            for profile in profiles:
                t0 = time.perf_counter()
                res = run_st_dbscan(points, profile)
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                ns_results.append(res)
                summary = summarize_result_dict(res, top_n=12)
                summary["runtime_ms"] = elapsed_ms
                ns_summaries.append(summary)
                print(
                    f"[{schema}] {profile.profile_key:8s} "
                    f"({profile.eps_km:4.0f} km / {profile.eps_days:2.0f}d / min={profile.min_samples:2d}) -> "
                    f"{res.cluster_count:3d} clusters | "
                    f"{res.clustered_events:5d}/{res.total_events} clustered ({res.clustered_pct:5.2f}%) | "
                    f"{elapsed_ms:6.1f} ms"
                )
            persist_results_to_db(conn, schema, ns_results)
            report["namespaces"][schema] = {
                "total_active_events": len(points),
                "profiles": ns_summaries,
            }
    finally:
        conn.close()

    if manifest_path is not None:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"Wrote experiment manifest: {manifest_path}")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Magnitara ST-DBSCAN batch experiment.")
    parser.add_argument("--database-url", default=DEFAULT_DATABASE_URL)
    parser.add_argument(
        "--schemas",
        default="public,replay",
        help="Comma-separated schemas to cluster (public,replay).",
    )
    parser.add_argument(
        "--manifest-out",
        default="data/manifests/st_dbscan_experiment_v1.json",
        help="Output path for reproducible JSON experiment manifest.",
    )
    args = parser.parse_args()
    schemas = [s.strip() for s in args.schemas.split(",") if s.strip()]
    run_experiment(
        database_url=args.database_url,
        schemas=schemas,
        manifest_path=Path(args.manifest_out) if args.manifest_out else None,
    )


if __name__ == "__main__":
    main()
