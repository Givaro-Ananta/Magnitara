"""Unit & PostGIS integration tests for ST-DBSCAN spatio-temporal clustering (PRD §3.3)."""

from __future__ import annotations

import os
from pathlib import Path
import unittest

from pipeline.analytics.st_dbscan import (
    DEFAULT_PROFILES,
    SeismicPoint,
    StDbscanProfile,
    haversine_km,
    parse_utc_epoch,
    run_st_dbscan,
)

ROOT = Path(__file__).resolve().parents[1]
MIGRATION_004 = ROOT / "db/migrations/004_st_dbscan_clusters.sql"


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


def _pt(
    event_id: str,
    ts: str,
    lat: float,
    lon: float,
    mag: float = 5.0,
    depth: float = 15.0,
    region: str = "Lepas pantai",
    nearest: str | None = "Maluku",
) -> SeismicPoint:
    return SeismicPoint(
        source="usgs_fdsn",
        source_event_id=event_id,
        event_time_utc=ts,
        epoch_sec=parse_utc_epoch(ts),
        lat=lat,
        lon=lon,
        magnitude=mag,
        depth_km=depth,
        region_group=region,
        nearest_island_group=nearest,
        place=f"Test {event_id}",
    )


class TestStDbscanAlgorithmOffline(unittest.TestCase):
    def test_haversine_geodetic_reference_distances(self) -> None:
        self.assertAlmostEqual(haversine_km(-8.5, 116.5, -8.5, 116.5), 0.0, places=6)
        # 1 degree latitude ~= 111.195 km on IUGG mean sphere
        d_lat = haversine_km(0.0, 120.0, 1.0, 120.0)
        self.assertGreater(d_lat, 111.0)
        self.assertLess(d_lat, 111.4)
        # Jakarta to Surabaya ~= 662 km
        d_jkt_sby = haversine_km(-6.2088, 106.8456, -7.2575, 112.7521)
        self.assertGreater(d_jkt_sby, 650.0)
        self.assertLess(d_jkt_sby, 675.0)

    def test_temporal_separation_prevents_false_merge(self) -> None:
        profile = StDbscanProfile("test", "Test", eps_km=50.0, eps_days=10.0, min_samples=3, description="test")
        # Two dense groups at identical coordinates but separated by 60 days
        pts = [
            _pt("a1", "2020-01-01T00:00:00Z", -8.30, 116.50, mag=6.2),
            _pt("a2", "2020-01-02T00:00:00Z", -8.31, 116.51, mag=5.1),
            _pt("a3", "2020-01-03T00:00:00Z", -8.32, 116.52, mag=4.8),
            _pt("b1", "2020-03-10T00:00:00Z", -8.30, 116.50, mag=5.9),
            _pt("b2", "2020-03-11T00:00:00Z", -8.31, 116.51, mag=5.0),
            _pt("b3", "2020-03-12T00:00:00Z", -8.32, 116.52, mag=4.7),
            _pt("noise1", "2020-06-01T00:00:00Z", 1.50, 126.40, mag=5.2),
        ]
        res = run_st_dbscan(pts, profile)
        self.assertEqual(res.cluster_count, 2)
        self.assertEqual(res.clustered_events, 6)
        self.assertEqual(res.noise_events, 1)
        self.assertEqual(res.clustered_events + res.noise_events, res.total_events)
        # Rank 1 must be the higher peak magnitude (6.2 vs 5.9)
        self.assertEqual(res.clusters[0].peak_event_id, "a1")
        self.assertEqual(res.clusters[1].peak_event_id, "b1")

    def test_spatial_separation_and_border_point_absorption(self) -> None:
        profile = StDbscanProfile("test", "Test", eps_km=30.0, eps_days=7.0, min_samples=3, description="test")
        # Core group c1-c2-c3 (pairwise <= 25 km), plus border1 24.5 km east of c3 ONLY
        # (so border1 has only 2 neighbors {c3, border1} < min_samples=3), plus far1 noise.
        pts = [
            _pt("c1", "2021-05-01T00:00:00Z", 0.00, 120.00, mag=5.8),
            _pt("c2", "2021-05-01T12:00:00Z", 0.00, 120.05, mag=4.9),
            _pt("c3", "2021-05-02T00:00:00Z", 0.00, 120.22, mag=4.6),
            _pt("border1", "2021-05-03T00:00:00Z", 0.00, 120.44, mag=4.5),
            _pt("far1", "2021-05-02T06:00:00Z", 0.00, 121.80, mag=5.4),
        ]
        res = run_st_dbscan(pts, profile)
        self.assertEqual(res.cluster_count, 1)
        c = res.clusters[0]
        self.assertEqual(c.event_count, 4)
        self.assertEqual(c.core_count, 3)
        self.assertEqual(c.border_count, 1)
        self.assertEqual(res.noise_events, 1)

    def test_deterministic_regardless_of_input_order(self) -> None:
        profile = StDbscanProfile("test", "Test", eps_km=40.0, eps_days=10.0, min_samples=3, description="test")
        pts = [
            _pt("e1", "2022-01-01T00:00:00Z", -8.2, 116.4, mag=6.5),
            _pt("e2", "2022-01-02T00:00:00Z", -8.25, 116.45, mag=5.2),
            _pt("e3", "2022-01-03T00:00:00Z", -8.22, 116.42, mag=4.9),
            _pt("e4", "2022-01-04T00:00:00Z", -8.23, 116.43, mag=5.1),
            _pt("n1", "2022-08-01T00:00:00Z", 2.0, 127.0, mag=4.7),
        ]
        r_fwd = run_st_dbscan(pts, profile)
        r_rev = run_st_dbscan(list(reversed(pts)), profile)
        self.assertEqual(r_fwd.cluster_count, r_rev.cluster_count)
        self.assertEqual(r_fwd.clustered_events, r_rev.clustered_events)
        self.assertEqual(r_fwd.clusters[0].peak_event_id, r_rev.clusters[0].peak_event_id)
        self.assertEqual(r_fwd.clusters[0].centroid_lat, r_rev.clusters[0].centroid_lat)

    def test_migration_004_enforces_dual_namespace_and_conservation(self) -> None:
        sql = MIGRATION_004.read_text(encoding="utf-8")
        self.assertIn("public.st_dbscan_runs", sql)
        self.assertIn("public.st_dbscan_clusters", sql)
        self.assertIn("public.st_dbscan_members", sql)
        self.assertIn("replay.st_dbscan_runs", sql)
        self.assertIn("replay.st_dbscan_clusters", sql)
        self.assertIn("replay.st_dbscan_members", sql)
        self.assertIn("CHECK (clustered_events + noise_events = total_events)", sql)
        self.assertEqual(len(DEFAULT_PROFILES), 3)


class TestStDbscanPostGISIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = _try_pg_connect()
        if self.conn is None:
            self.skipTest("Local PostGIS not reachable; skipping live ST-DBSCAN DB integration test.")

    def tearDown(self) -> None:
        if self.conn is not None:
            self.conn.close()

    def test_public_and_replay_profiles_reconciled_and_valid_hulls(self) -> None:
        with self.conn.cursor() as cur:
            for schema in ("public", "replay"):
                cur.execute(
                    f"SELECT COUNT(*) FROM {schema}.events_current WHERE filter_eligible = TRUE"
                )
                active_total = cur.fetchone()[0]

                cur.execute(
                    f"""
                    SELECT profile_key, total_events, clustered_events, noise_events, cluster_count
                    FROM {schema}.st_dbscan_runs
                    ORDER BY eps_km ASC
                    """
                )
                runs = cur.fetchall()
                self.assertEqual(len(runs), 3, f"{schema} should have 3 profiles")
                for profile_key, total_ev, clustered_ev, noise_ev, cluster_cnt in runs:
                    self.assertEqual(total_ev, active_total)
                    self.assertEqual(clustered_ev + noise_ev, total_ev)
                    cur.execute(
                        f"SELECT COUNT(*) FROM {schema}.st_dbscan_members WHERE profile_key = %s",
                        (profile_key,),
                    )
                    self.assertEqual(cur.fetchone()[0], clustered_ev)
                    cur.execute(
                        f"""
                        SELECT COUNT(*),
                               COUNT(*) FILTER (WHERE hull_geom IS NOT NULL AND ST_IsValid(hull_geom))
                        FROM {schema}.st_dbscan_clusters
                        WHERE profile_key = %s
                        """,
                        (profile_key,),
                    )
                    cnt, valid_cnt = cur.fetchone()
                    self.assertEqual(cnt, cluster_cnt)
                    self.assertEqual(valid_cnt, cluster_cnt)


if __name__ == "__main__":
    unittest.main()
