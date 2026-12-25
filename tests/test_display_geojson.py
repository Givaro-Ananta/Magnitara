"""Offline contract & license provenance tests for the public MapLibre display GeoJSON."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.common.contract import load_rules
from pipeline.geo.export_display_geojson import (
    EXPECTED_DISPLAY_GROUPS,
    NATURAL_EARTH_IDN_PROVINCE_GROUPS,
    resolve_idn_region_group,
)

DISPLAY_GEOJSON = ROOT / "services/dashboard/public/geo/nusantara_regions_simplified.geojson"
RULES_PATH = ROOT / "config/region_mapping_v1.json"


def _iter_coords(coords: object):
    if isinstance(coords, list):
        if coords and isinstance(coords[0], (int, float)):
            yield float(coords[0]), float(coords[1])
        else:
            for item in coords:
                yield from _iter_coords(item)


class TestDisplayGeoJsonPublicDomain(unittest.TestCase):
    def test_province_mapping_covers_all_seven_idn_island_groups(self) -> None:
        mapped_groups = set(NATURAL_EARTH_IDN_PROVINCE_GROUPS.values())
        expected_idn = {g for g in EXPECTED_DISPLAY_GROUPS if g != "Negara tetangga"}
        self.assertEqual(mapped_groups, expected_idn)
        self.assertEqual(resolve_idn_region_group("ID-AC"), "Sumatra")
        self.assertEqual(resolve_idn_region_group("ID-JK"), "Jawa")
        self.assertEqual(resolve_idn_region_group("ID-KI"), "Kalimantan")
        self.assertEqual(resolve_idn_region_group("ID-ST"), "Sulawesi")
        self.assertEqual(resolve_idn_region_group("ID-BA"), "Bali–Nusa Tenggara")
        self.assertEqual(resolve_idn_region_group("ID-MA"), "Maluku")
        self.assertEqual(resolve_idn_region_group("ID-PA"), "Papua")
        self.assertEqual(resolve_idn_region_group(None, "Kalimantan Utara"), "Kalimantan")
        self.assertIsNone(resolve_idn_region_group("XX-99", "Unknown"))

    def test_public_geojson_uses_natural_earth_public_domain_and_matches_schema(self) -> None:
        self.assertTrue(DISPLAY_GEOJSON.exists(), "Public display GeoJSON must exist")
        raw_text = DISPLAY_GEOJSON.read_text(encoding="utf-8")
        self.assertNotIn("gadm", raw_text.lower(), "Public display GeoJSON must not originate from GADM")

        payload = json.loads(raw_text)
        self.assertEqual(payload.get("type"), "FeatureCollection")

        meta = payload.get("metadata", {})
        self.assertIn("Natural Earth", meta.get("source", ""))
        self.assertIn("Public Domain", meta.get("license", ""))

        features = payload.get("features", [])
        self.assertEqual(len(features), len(EXPECTED_DISPLAY_GROUPS))

        groups_seen: list[str] = []
        rules = load_rules(RULES_PATH)
        bbox = rules["bbox"]

        for feat in features:
            self.assertEqual(feat.get("type"), "Feature")
            props = feat.get("properties", {})
            grp = props.get("region_group")
            self.assertIn(grp, EXPECTED_DISPLAY_GROUPS)
            groups_seen.append(grp)

            expected_is_idn = grp != "Negara tetangga"
            self.assertIs(props.get("is_indonesia"), expected_is_idn)

            geom = feat.get("geometry", {})
            self.assertEqual(geom.get("type"), "MultiPolygon")
            polys = geom.get("coordinates", [])
            self.assertGreater(len(polys), 0, f"{grp} must contain at least one polygon")

            coord_count = 0
            for lon, lat in _iter_coords(polys):
                coord_count += 1
                self.assertGreaterEqual(lon, bbox["min_lon"] - 0.01)
                self.assertLessEqual(lon, bbox["max_lon"] + 0.01)
                self.assertGreaterEqual(lat, bbox["min_lat"] - 0.01)
                self.assertLessEqual(lat, bbox["max_lat"] + 0.01)
            self.assertGreater(coord_count, 10)

        self.assertEqual(sorted(groups_seen), list(EXPECTED_DISPLAY_GROUPS))


if __name__ == "__main__":
    unittest.main()
