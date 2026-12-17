"""Idempotent PostGIS loader for GADM v4.1 reference polygons and classified USGS events."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg2
from osgeo import gdal, ogr

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

gdal.UseExceptions()
ogr.UseExceptions()


def run_migration(conn: psycopg2.extensions.connection, sql_path: Path) -> None:
    sql = sql_path.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql)
    conn.commit()


def load_reference_regions(
    conn: psycopg2.extensions.connection,
    gpkg_path: Path,
    reference_version: str,
) -> int:
    ds = ogr.Open(str(gpkg_path), 0)
    if ds is None:
        raise RuntimeError(f"Unable to open {gpkg_path}")
    layer = ds.GetLayerByName("reference_regions")

    sql = """
        INSERT INTO public.reference_regions (
            region_code, country_iso, region_name, region_group,
            priority, source_layer, rules_version, reference_version, geom
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, ST_Multi(ST_GeomFromWKB(%s, 4326))
        )
        ON CONFLICT (region_code) DO UPDATE SET
            country_iso       = EXCLUDED.country_iso,
            region_name       = EXCLUDED.region_name,
            region_group      = EXCLUDED.region_group,
            priority          = EXCLUDED.priority,
            source_layer      = EXCLUDED.source_layer,
            rules_version     = EXCLUDED.rules_version,
            reference_version = EXCLUDED.reference_version,
            geom              = EXCLUDED.geom
    """

    count = 0
    with conn.cursor() as cur:
        for feat in layer:
            wkb = bytes(feat.GetGeometryRef().ExportToWkb())
            cur.execute(
                sql,
                (
                    feat.GetField("region_code"),
                    feat.GetField("country_iso"),
                    feat.GetField("region_name"),
                    feat.GetField("region_group"),
                    int(feat.GetField("priority")),
                    feat.GetField("source_layer"),
                    feat.GetField("rules_version"),
                    reference_version,
                    psycopg2.Binary(wkb),
                ),
            )
            count += 1
        cur.execute(
            """
            DO $$
            BEGIN
                IF to_regprocedure('public.refresh_reference_idn_subdivided()') IS NOT NULL THEN
                    PERFORM public.refresh_reference_idn_subdivided();
                END IF;
            END $$;
            """
        )
    conn.commit()
    ds = None
    return count


def load_classified_events(
    conn: psycopg2.extensions.connection,
    classified_jsonl: Path,
    *,
    commit_every: int = 500,
) -> dict[str, int]:
    sql = """
        SELECT public.upsert_event_revision(
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s::jsonb
        )
    """
    stats = {"processed": 0, "inserted_or_updated": 0, "duplicate_ignored": 0}
    with conn.cursor() as cur, open(classified_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            cur.execute(
                sql,
                (
                    r["source"],
                    r["source_event_id"],
                    r["event_time_utc"],
                    r["source_updated_at"],
                    r["ingested_at_utc"],
                    r["lat"],
                    r["lon"],
                    r["depth_km"],
                    r["magnitude"],
                    r["magnitude_type"],
                    r["source_url"],
                    r["mode"],
                    r["payload_hash"],
                    r["mag_band"],
                    r["depth_band"],
                    r["is_depth_extreme"],
                    r["is_active"],
                    r["filter_eligible"],
                    r["region_group"],
                    r["region_code"],
                    r["region_name"],
                    r["country_iso"],
                    r["reference_version"],
                    r["rules_version"],
                    json.dumps(r["source_attributes"], ensure_ascii=False),
                ),
            )
            outcome = cur.fetchone()[0]
            stats["processed"] += 1
            stats[outcome] = stats.get(outcome, 0) + 1
            if stats["processed"] % commit_every == 0:
                conn.commit()
    conn.commit()
    return stats


def verify_postgis_parity(conn: psycopg2.extensions.connection, sample_limit: int = 500) -> int:
    """Compare stored Python classification against PostGIS ST_Covers function."""
    sql = """
        SELECT COUNT(*)
        FROM (
            SELECT e.source_event_id, e.region_group, e.region_code,
                   c.region_group AS pg_group, c.region_code AS pg_code
            FROM public.events_current e
            CROSS JOIN LATERAL public.classify_point_region(e.lat, e.lon) c
            ORDER BY e.event_time_utc DESC
            LIMIT %s
        ) t
        WHERE t.region_group <> t.pg_group OR t.region_code <> t.pg_code
    """
    with conn.cursor() as cur:
        cur.execute(sql, (sample_limit,))
        return int(cur.fetchone()[0])


def main() -> None:
    parser = argparse.ArgumentParser(description="Load reference polygons and classified events into PostGIS")
    parser.add_argument(
        "--dsn",
        default=os.environ.get("DATABASE_URL", "postgresql://magnitara:magnitara@localhost:5432/magnitara"),
    )
    parser.add_argument("--migration", type=Path, default=ROOT / "db/migrations/001_init_postgis.sql")
    parser.add_argument("--reference", type=Path, default=ROOT / "data/reference/gadm41_nusantara_v1.gpkg")
    parser.add_argument("--reference-version", default="gadm41-nusantara-v1")
    parser.add_argument("--events", type=Path, default=ROOT / "data/curated/events_classified_v1.jsonl")
    parser.add_argument("--verify-parity-limit", type=int, default=500)
    args = parser.parse_args()

    conn = psycopg2.connect(args.dsn)
    try:
        run_migration(conn, args.migration)
        n_regions = load_reference_regions(conn, args.reference, args.reference_version)
        stats = load_classified_events(conn, args.events)
        mismatches = verify_postgis_parity(conn, args.verify_parity_limit)
        print(
            f"PostGIS load complete | regions={n_regions} | "
            f"events={stats['processed']} (new/upd={stats['inserted_or_updated']}, dup={stats['duplicate_ignored']}) | "
            f"spatial_parity_mismatches={mismatches}/{args.verify_parity_limit}"
        )
        if mismatches > 0:
            raise SystemExit(1)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
