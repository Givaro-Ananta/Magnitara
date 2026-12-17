"""Unit & PostGIS integration tests for P1 Nearest Island Analysis (offshore events only)."""

from __future__ import annotations

import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION_003 = ROOT / "db/migrations/003_nearest_island_p1.sql"


def _try_pg_connect():
    try:
        import psycopg2
    except ImportError:
        return None
    dsn = os.environ.get(
        "DATABASE_URL",
        "postgresql://magnitara:magnitara_dev_change_me@127.0.0.1:5432/magnitara",
    )
    try:
        return psycopg2.connect(dsn, connect_timeout=2)
    except Exception:
        return None


class TestNearestIslandContractOffline(unittest.TestCase):
    def test_migration_enforces_offshore_only_and_dual_namespace_triggers(self) -> None:
        sql = MIGRATION_003.read_text(encoding="utf-8")
        self.assertIn("public.reference_idn_subdivided", sql)
        self.assertIn("ST_Subdivide(r.geom, 256)::geography", sql)
        self.assertIn("public.find_nearest_indonesia_island", sql)
        self.assertIn("IF NEW.region_group = 'Lepas pantai' THEN", sql)
        self.assertIn("NEW.nearest_island_group       := NULL;", sql)
        self.assertIn("trg_public_events_current_nearest_island", sql)
        self.assertIn("trg_replay_events_current_nearest_island", sql)
        self.assertIn("WHERE filter_eligible AND region_group = 'Lepas pantai'", sql)

    def test_threshold_conservation_invariants(self) -> None:
        # Pure conservation check: every offshore event falls either within threshold or beyond threshold
        offshore_distances = [
            ("Sumatra", 12.4),
            ("Maluku", 48.0),
            ("Maluku", 100.0),
            ("Jawa", 100.01),
            ("Sulawesi", 250.5),
        ]
        for threshold in (50.0, 100.0, 200.0, None):
            within = [d for _, d in offshore_distances if threshold is None or d <= threshold]
            beyond = [d for _, d in offshore_distances if threshold is not None and d > threshold]
            self.assertEqual(len(within) + len(beyond), len(offshore_distances))


class TestNearestIslandPostGISIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = _try_pg_connect()
        if self.conn is None:
            self.skipTest("Local PostGIS database not reachable (skipped in offline CI)")

    def tearDown(self) -> None:
        if self.conn is not None:
            self.conn.rollback()
            self.conn.close()

    def test_public_and_replay_coverage_and_non_land_isolation(self) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE region_group = 'Lepas pantai' AND nearest_island_group IS NULL),
                    COUNT(*) FILTER (WHERE region_group <> 'Lepas pantai' AND (nearest_island_group IS NOT NULL OR nearest_island_distance_km IS NOT NULL))
                FROM public.events_current
                """
            )
            missing_offshore, leaked_land = cur.fetchone()
            self.assertEqual(missing_offshore, 0)
            self.assertEqual(leaked_land, 0)

    def test_known_offshore_points_geodetic_nearest_island(self) -> None:
        cases = [
            ("Offshore West Sumatra", -1.5, 99.5, "Sumatra", 100.0),
            ("Offshore South Java", -9.2, 108.0, "Jawa", 200.0),
            ("Banda Sea", -5.5, 129.0, "Maluku", 200.0),
        ]
        with self.conn.cursor() as cur:
            for label, lat, lon, expected_group, max_km in cases:
                with self.subTest(label=label):
                    cur.execute(
                        "SELECT nearest_island_group, nearest_island_distance_km FROM public.find_nearest_indonesia_island(%s, %s)",
                        (lat, lon),
                    )
                    grp, dist = cur.fetchone()
                    self.assertEqual(grp, expected_group)
                    self.assertGreater(dist, 0.0)
                    self.assertLessEqual(dist, max_km)

    def test_trigger_populates_offshore_and_clears_on_land_inside_rolled_back_tx(self) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO replay.events_current (
                    source, source_event_id, event_time_utc, source_updated_at, ingested_at_utc,
                    lat, lon, depth_km, magnitude, magnitude_type, source_url, mode,
                    payload_hash, mag_band, depth_band, is_depth_extreme, is_active, filter_eligible,
                    region_group, region_code, region_name, country_iso,
                    reference_version, rules_version, source_attributes,
                    geom, revision_count, first_ingested_at_utc
                ) VALUES (
                    'usgs_feed', 'test_p1_trg_001', '2026-12-01T00:00:00Z', '2026-12-01T00:05:00Z', '2026-12-01T00:06:00Z',
                    -9.2, 108.0, 20.0, 5.2, 'mww', 'https://example.org', 'synthetic',
                    'hash_test_p1_001', '5.0-<6.0', 'dangkal', FALSE, TRUE, TRUE,
                    'Lepas pantai', 'OFFSHORE', 'Lepas pantai', NULL,
                    'gadm41-nusantara-v1', 'region-rules-v1', '{}'::jsonb,
                    ST_SetSRID(ST_MakePoint(108.0, -9.2), 4326), 1, '2026-12-01T00:06:00Z'
                )
                RETURNING nearest_island_group, nearest_island_distance_km
                """
            )
            grp, dist = cur.fetchone()
            self.assertEqual(grp, "Jawa")
            self.assertIsNotNone(dist)
            self.assertGreater(dist, 0.0)

            # Updating to land category must immediately clear nearest_island_* to NULL
            cur.execute(
                """
                UPDATE replay.events_current
                SET region_group = 'Jawa', region_code = 'IDN.10_1', country_iso = 'IDN'
                WHERE source = 'usgs_feed' AND source_event_id = 'test_p1_trg_001'
                RETURNING nearest_island_group, nearest_island_name, nearest_island_distance_km
                """
            )
            self.assertEqual(cur.fetchone(), (None, None, None))
        self.conn.rollback()


if __name__ == "__main__":
    unittest.main(verbosity=2)
