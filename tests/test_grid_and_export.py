"""Unit & live API integration tests for Grid 2° vs 4° sparsity analytics & CSV/GeoJSON export (PRD §3.2)."""

from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
import unittest
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
API_HANDLERS_RS = ROOT / "services/api/src/handlers.rs"
API_BASE = os.environ.get("MAGNITARA_API_BASE", "http://127.0.0.1:8080")


def _try_api_get(path: str):
    try:
        with urllib.request.urlopen(API_BASE + path, timeout=5) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except Exception:
        return None


class TestGridAndExportOfflineContract(unittest.TestCase):
    def test_grid_rollup_and_sparsity_math_invariants(self) -> None:
        # 2° grid over 48° lon x 20° lat = 240 cells; 4° grid = 60 cells.
        # Rolling up (ix2, iy2) -> (ix2 // 2, iy2 // 2) must conserve total events and never decrease occupancy %.
        sample_2deg = {
            (0, 0): 12,
            (1, 0): 8,
            (0, 1): 5,
            (10, 4): 400,
            (23, 9): 25,
        }
        rollup_4deg: dict[tuple[int, int], int] = {}
        for (ix2, iy2), cnt in sample_2deg.items():
            key = (ix2 // 2, iy2 // 2)
            rollup_4deg[key] = rollup_4deg.get(key, 0) + cnt

        self.assertEqual(sum(sample_2deg.values()), sum(rollup_4deg.values()))
        occ2 = len(sample_2deg) / 240.0
        occ4 = len(rollup_4deg) / 60.0
        self.assertGreaterEqual(occ4, occ2)
        self.assertEqual(rollup_4deg[(0, 0)], 25)
        self.assertEqual(rollup_4deg[(11, 4)], 25)

    def test_handlers_expose_export_csv_and_geojson_with_disclaimer(self) -> None:
        src = API_HANDLERS_RS.read_text(encoding="utf-8")
        self.assertIn("pub async fn export_events", src)
        self.assertIn("compute_grid_density_stats", src)
        self.assertIn("text/csv; charset=utf-8", src)
        self.assertIn("application/geo+json; charset=utf-8", src)
        self.assertIn("Bukan prediksi gempa", src)


class TestGridAndExportLiveAPI(unittest.TestCase):
    def setUp(self) -> None:
        ping = _try_api_get("/health")
        if ping is None or ping[0] != 200:
            self.skipTest("Local Magnitara API not reachable (skipped in offline CI)")
        # Skip if running container predates /api/v1/events/export
        probe = _try_api_get("/api/v1/analytics/grid?step=2&start=2006-01-01T00:00:00Z&end=2026-12-15T16:17:11.230Z")
        if probe is None or "comparison" not in json.loads(probe[2]):
            self.skipTest("Live API container does not yet serve grid comparison")

    def test_grid_2deg_and_4deg_comparison_reconciles_22164(self) -> None:
        qs = "start=2006-01-01T00:00:00Z&end=2026-12-15T16:17:11.230Z"
        s2, _, b2 = _try_api_get(f"/api/v1/analytics/grid?{qs}&step=2")
        s4, _, b4 = _try_api_get(f"/api/v1/analytics/grid?{qs}&step=4")
        self.assertEqual(s2, 200)
        self.assertEqual(s4, 200)
        g2 = json.loads(b2)
        g4 = json.loads(b4)

        self.assertEqual(g2["total_grid_cells"], 240)
        self.assertEqual(g4["total_grid_cells"], 60)
        self.assertEqual(g2["total_events"], g4["total_events"])
        self.assertEqual(sum(c["count"] for c in g2["cells"]), g2["total_events"])
        self.assertEqual(sum(c["count"] for c in g4["cells"]), g4["total_events"])
        self.assertEqual(len(g2["comparison"]), 2)
        m2, m4 = g2["comparison"]
        self.assertEqual(m2["occupied_cells"] + m2["empty_cells"], 240)
        self.assertEqual(m4["occupied_cells"] + m4["empty_cells"], 60)
        self.assertGreaterEqual(m4["occupancy_pct"], m2["occupancy_pct"])

    def test_filtered_csv_and_geojson_export_headers_counts_and_replay_isolation(self) -> None:
        qs = "start=2006-01-01T00:00:00Z&end=2026-12-15T16:17:11.230Z&region=Kalimantan"
        st_csv, hdr_csv, raw_csv = _try_api_get(f"/api/v1/events/export?{qs}&format=csv")
        self.assertEqual(st_csv, 200)
        self.assertIn("text/csv", hdr_csv.get("content-type", hdr_csv.get("Content-Type", "")))
        rows = list(csv.DictReader(io.StringIO(raw_csv.decode("utf-8"))))
        self.assertEqual(len(rows), 17)
        for row in rows:
            self.assertEqual(row["region_group"], "Kalimantan")
            # Land events must keep nearest_island_* empty (null preserved, never "0")
            self.assertEqual(row["nearest_island_group"], "")
            self.assertEqual(row["nearest_island_distance_km"], "")

        st_geo, hdr_geo, raw_geo = _try_api_get(f"/api/v1/events/export?{qs}&format=geojson")
        self.assertEqual(st_geo, 200)
        self.assertIn("geo+json", hdr_geo.get("content-type", hdr_geo.get("Content-Type", "")))
        gj = json.loads(raw_geo.decode("utf-8"))
        self.assertEqual(gj["type"], "FeatureCollection")
        self.assertEqual(gj["metadata"]["count"], 17)
        self.assertEqual(len(gj["features"]), 17)
        self.assertIn("Bukan prediksi", gj["metadata"]["disclaimer"])

        # Replay namespace isolation
        st_rep, _, raw_rep = _try_api_get("/api/v1/events/export?dataset=replay&format=csv")
        self.assertEqual(st_rep, 200)
        rep_rows = list(csv.DictReader(io.StringIO(raw_rep.decode("utf-8"))))
        self.assertEqual(len(rep_rows), 994)


if __name__ == "__main__":
    unittest.main()
