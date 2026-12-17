"""Offline unit & integration test suite for Stage 2 & Stage 3 (Magnitara)."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.batch.freeze_usgs_snapshot import freeze_usgs_snapshot
from pipeline.common.contract import (
    CONTRACT_FIELDS,
    classify_depth,
    classify_magnitude_band,
    epoch_ms_to_iso_utc,
    load_rules,
    normalize_usgs_feature,
)

RULES_PATH = ROOT / "config/region_mapping_v1.json"
REF_GPKG = ROOT / "data/reference/gadm41_nusantara_v1.gpkg"
REF_MANIFEST = ROOT / "data/manifests/gadm41_reference_v1.json"
USGS_MANIFEST = ROOT / "data/manifests/usgs_snapshot_v1.json"
CLASSIFIED_JSONL = ROOT / "data/curated/events_classified_v1.jsonl"
CLASSIFICATION_AUDIT = ROOT / "data/curated/classification_audit_v1.json"


def _sample_feature(**overrides: object) -> dict:
    feat = {
        "type": "Feature",
        "id": "us_test_001",
        "properties": {
            "mag": 5.1,
            "place": "50 km S of Test",
            "time": 1709251199999,  # 2024-02-29T23:59:59.999Z (leap year)
            "updated": 1709251260000,
            "tz": None,
            "url": "https://earthquake.usgs.gov/earthquakes/eventpage/us_test_001",
            "felt": None,
            "cdi": None,
            "mmi": None,
            "alert": None,
            "status": "reviewed",
            "tsunami": 0,
            "magType": "mww",
            "type": "earthquake",
        },
        "geometry": {"type": "Point", "coordinates": [107.6191, -6.9175, 15.0]},
    }
    for k, v in overrides.items():
        if k in ("id", "geometry"):
            feat[k] = v
        else:
            feat["properties"][k] = v
    return feat


class TestContractAndNormalization(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rules = load_rules(RULES_PATH)

    def test_contract_12_fields_and_leap_year(self) -> None:
        rec, q = normalize_usgs_feature(
            _sample_feature(),
            source="usgs_fdsn",
            mode="batch",
            ingested_at_utc="2026-12-16T00:00:00.000Z",
            rules=self.rules,
        )
        self.assertIsNone(q)
        assert rec is not None
        for f in CONTRACT_FIELDS:
            self.assertIn(f, rec)
        self.assertEqual(rec["event_time_utc"], "2024-02-29T23:59:59.999Z")
        self.assertEqual(rec["mag_band"], "5.0-<6.0")
        self.assertEqual(rec["depth_band"], "dangkal")
        self.assertFalse(rec["is_depth_extreme"])
        self.assertTrue(rec["filter_eligible"])

    def test_null_preservation_not_coerced_to_zero(self) -> None:
        feat = _sample_feature(
            magType=None,
            updated=None,
            geometry={"type": "Point", "coordinates": [107.6, -6.9, None]},
        )
        rec, q = normalize_usgs_feature(
            feat,
            source="usgs_feed",
            mode="live",
            ingested_at_utc="2026-12-16T00:00:00.000Z",
            rules=self.rules,
        )
        self.assertIsNone(q)
        assert rec is not None
        self.assertIsNone(rec["depth_km"])
        self.assertIsNone(rec["magnitude_type"])
        self.assertIsNone(rec["source_updated_at"])
        self.assertEqual(rec["depth_band"], "tidak_diketahui")
        self.assertFalse(rec["is_depth_extreme"])

    def test_depth_bands_and_extreme_flags(self) -> None:
        self.assertEqual(classify_depth(-2.5), ("dangkal", True))
        self.assertEqual(classify_depth(0.0), ("dangkal", False))
        self.assertEqual(classify_depth(69.99), ("dangkal", False))
        self.assertEqual(classify_depth(70.0), ("menengah", False))
        self.assertEqual(classify_depth(299.99), ("menengah", False))
        self.assertEqual(classify_depth(300.0), ("dalam", False))
        self.assertEqual(classify_depth(700.0), ("dalam", False))
        self.assertEqual(classify_depth(700.1), ("dalam", True))
        self.assertEqual(classify_depth(None), ("tidak_diketahui", False))

        # Negative depth preserves raw value without clamping to 0
        feat = _sample_feature(geometry={"type": "Point", "coordinates": [107.6, -6.9, -1.8]})
        rec, q = normalize_usgs_feature(
            feat,
            source="usgs_feed",
            mode="live",
            ingested_at_utc="2026-12-16T00:00:00.000Z",
            rules=self.rules,
        )
        self.assertIsNone(q)
        assert rec is not None
        self.assertEqual(rec["depth_km"], -1.8)
        self.assertEqual(rec["depth_band"], "dangkal")
        self.assertTrue(rec["is_depth_extreme"])

    def test_magnitude_bands_and_revised_below_threshold_or_deleted(self) -> None:
        self.assertEqual(classify_magnitude_band(4.4), "<4.5")
        self.assertEqual(classify_magnitude_band(4.5), "4.5-<5.0")
        self.assertEqual(classify_magnitude_band(5.0), "5.0-<6.0")
        self.assertEqual(classify_magnitude_band(6.0), "6.0-<7.0")
        self.assertEqual(classify_magnitude_band(7.0), ">=7.0")

        rec_low, _ = normalize_usgs_feature(
            _sample_feature(mag=4.4),
            source="usgs_feed",
            mode="live",
            ingested_at_utc="2026-12-16T00:00:00.000Z",
            rules=self.rules,
        )
        assert rec_low is not None
        self.assertFalse(rec_low["filter_eligible"])
        self.assertTrue(rec_low["is_active"])

        rec_del, _ = normalize_usgs_feature(
            _sample_feature(status="deleted"),
            source="usgs_feed",
            mode="live",
            ingested_at_utc="2026-12-16T00:00:00.000Z",
            rules=self.rules,
        )
        assert rec_del is not None
        self.assertFalse(rec_del["is_active"])
        self.assertFalse(rec_del["filter_eligible"])

    def test_quarantine_corrupt_synthetic_fixtures(self) -> None:
        bad_cases = [
            _sample_feature(id=""),
            _sample_feature(time=None),
            _sample_feature(geometry={"type": "Point", "coordinates": [107.6, 95.0, 10.0]}),
            _sample_feature(geometry={"type": "Polygon", "coordinates": []}),
            _sample_feature(mag=float("nan")),
        ]
        for bad in bad_cases:
            rec, q = normalize_usgs_feature(
                bad,
                source="usgs_fdsn",
                mode="synthetic",
                ingested_at_utc="2026-12-16T00:00:00.000Z",
                rules=self.rules,
            )
            self.assertIsNone(rec)
            self.assertIsNotNone(q)
            self.assertGreater(len(q["reasons"]), 0)

    def test_overwrite_protection_on_frozen_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            manifest = t / "manifest.json"
            manifest.write_text("{}", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                freeze_usgs_snapshot(
                    ROOT / "data/raw/usgs/usgs_2016_2026.geojson",
                    RULES_PATH,
                    t / "norm.jsonl",
                    t / "quar.jsonl",
                    manifest,
                    force=False,
                )

    def test_epoch_conversion_precision(self) -> None:
        self.assertEqual(epoch_ms_to_iso_utc(1797351399000), "2026-12-15T16:16:39.000Z")


@unittest.skipUnless(
    REF_GPKG.exists() and CLASSIFIED_JSONL.exists(),
    "Local frozen GADM GeoPackage / classified archive not present (excluded from Git)",
)
class TestSpatialReferenceAndClassification(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from pipeline.geo.classify_events import SpatialRegionClassifier

        cls.rules = load_rules(RULES_PATH)
        cls.classifier = SpatialRegionClassifier(REF_GPKG, cls.rules)

    def test_reference_geopackage_checksum_and_validity(self) -> None:
        from osgeo import ogr

        manifest = json.loads(REF_MANIFEST.read_text(encoding="utf-8"))
        h = hashlib.sha256(REF_GPKG.read_bytes()).hexdigest()
        self.assertEqual(h, manifest["output_gpkg"]["sha256"])
        self.assertEqual(manifest["validation"]["indonesia_provinces_count"], 34)
        self.assertEqual(manifest["validation"]["invalid_after_write"], 0)

        ds = ogr.Open(str(REF_GPKG), 0)
        layer = ds.GetLayerByName("reference_regions")
        count = 0
        for feat in layer:
            count += 1
            self.assertTrue(feat.GetGeometryRef().IsValid())
        ds = None
        self.assertEqual(count, manifest["validation"]["total_regions"])

    def test_seven_indonesia_mainland_groups(self) -> None:
        cases = [
            ("Banda Aceh", 5.5483, 95.3238, "Sumatra"),
            ("Bandung", -6.9175, 107.6191, "Jawa"),
            ("Palangkaraya", -2.2136, 113.9108, "Kalimantan"),
            ("Palu", -0.8917, 119.8707, "Sulawesi"),
            ("Denpasar", -8.6705, 115.2126, "Bali–Nusa Tenggara"),
            ("Ambon", -3.6954, 128.1814, "Maluku"),
            ("Jayapura", -2.5916, 140.6690, "Papua"),
        ]
        for label, lat, lon, expected in cases:
            with self.subTest(label=label):
                res = self.classifier.classify_point(lat, lon)
                self.assertEqual(res["region_group"], expected)
                self.assertEqual(res["country_iso"], "IDN")

    def test_small_indonesian_islands_preserved(self) -> None:
        islands = [
            ("Nias", 1.10, 97.60, "Sumatra"),
            ("Siberut/Mentawai", -1.40, 98.90, "Sumatra"),
            ("Natuna Besar", 3.95, 108.25, "Sumatra"),
            ("Madura", -7.05, 113.45, "Jawa"),
            ("Lombok", -8.65, 116.32, "Bali–Nusa Tenggara"),
            ("Ternate", 0.79, 127.36, "Maluku"),
            ("Sangihe", 3.55, 125.55, "Sulawesi"),
            ("Biak", -1.05, 136.00, "Papua"),
        ]
        for label, lat, lon, expected in islands:
            with self.subTest(island=label):
                res = self.classifier.classify_point(lat, lon)
                self.assertEqual(res["region_group"], expected)
                self.assertEqual(res["country_iso"], "IDN")

    def test_neighbor_countries(self) -> None:
        neighbors = [
            ("Kota Kinabalu, Malaysia", 5.9804, 116.0735, "MYS"),
            ("Singapore", 1.3521, 103.8198, "SGP"),
            ("Bandar Seri Begawan, Brunei", 4.9031, 114.9398, "BRN"),
            ("Dili, Timor-Leste", -8.5569, 125.5603, "TLS"),
            ("Kiunga, Papua New Guinea", -6.1219, 141.2906, "PNG"),
            ("Davao, Philippines", 7.1907, 125.4553, "PHL"),
            ("Hat Yai, Thailand", 7.0086, 100.4747, "THA"),
            ("Koror, Palau", 7.3419, 134.4793, "PLW"),
            ("Melville Island, Australia", -11.55, 130.95, "AUS"),
            ("Christmas Island", -10.48, 105.63, "CXR"),
            ("North Keeling, Cocos", -11.832, 96.825, "CCK"),
        ]
        for label, lat, lon, expected_iso in neighbors:
            with self.subTest(neighbor=label):
                res = self.classifier.classify_point(lat, lon)
                self.assertEqual(res["region_group"], "Negara tetangga")
                self.assertEqual(res["country_iso"], expected_iso)

    def test_offshore_and_unmapped_cases(self) -> None:
        offshore = [
            ("Indian Ocean S of Java", -9.5, 108.0),
            ("Banda Sea", -6.0, 128.0),
            ("Molucca Sea", 1.5, 126.5),
        ]
        for label, lat, lon in offshore:
            with self.subTest(sea=label):
                res = self.classifier.classify_point(lat, lon)
                self.assertEqual(res["region_group"], "Lepas pantai")
                self.assertEqual(res["region_code"], "OFFSHORE")

        unmapped = [
            ("Tokyo (outside bbox)", 35.68, 139.76, "OUT_OF_BBOX"),
            ("South of bbox", -12.5, 110.0, "OUT_OF_BBOX"),
            ("Null lat", None, 110.0, "INVALID_COORDS"),
        ]
        for label, lat, lon, code in unmapped:
            with self.subTest(case=label):
                res = self.classifier.classify_point(lat, lon)
                self.assertEqual(res["region_group"], "Tidak terpetakan")
                self.assertEqual(res["region_code"], code)

    def test_shared_boundary_tie_break_prefers_indonesia_deterministically(self) -> None:
        # Extract an actual shared vertex between IDN.23_1 (Papua) and PNG from the frozen GPKG
        by_code = {r.region_code: r for r in self.classifier.regions}
        shared = by_code["IDN.23_1"].geom.Intersection(by_code["PNG"].geom)
        self.assertFalse(shared.IsEmpty(), "Expected shared border between Papua (IDN.23_1) and PNG")

        # Grab a point lying directly on the shared border
        if shared.GetGeometryCount() > 0:
            sub = shared.GetGeometryRef(0)
            while sub.GetGeometryCount() > 0:
                sub = sub.GetGeometryRef(0)
            lon, lat = sub.GetPoint_2D(0)
        else:
            lon, lat = shared.GetPoint_2D(0)

        res = self.classifier.classify_point(lat, lon, collect_matches=True)
        self.assertGreaterEqual(res["match_count"], 2)
        self.assertTrue(res["tie_break_applied"])
        self.assertEqual(res["region_group"], "Papua")
        self.assertEqual(res["country_iso"], "IDN")

    def test_full_archive_conservation_and_partial_2026_label(self) -> None:
        usgs_manifest = json.loads(USGS_MANIFEST.read_text(encoding="utf-8"))
        audit = json.loads(CLASSIFICATION_AUDIT.read_text(encoding="utf-8"))

        expected_total = usgs_manifest["audit"]["normalized_valid"]
        self.assertEqual(expected_total, 11404)
        self.assertEqual(audit["total_events"], expected_total)
        self.assertTrue(audit["conservation_check"]["exact_match"])
        self.assertEqual(audit["conservation_check"]["sum_all_region_groups"], expected_total)
        self.assertEqual(audit["conservation_check"]["sum_magnitude_bands"], expected_total)
        self.assertEqual(audit["conservation_check"]["sum_depth_bands"], expected_total)

        # Verify classified JSONL has zero duplicate event IDs and exact line count
        seen_ids: set[str] = set()
        line_count = 0
        with open(CLASSIFIED_JSONL, "r", encoding="utf-8") as f:
            for line in f:
                rec = json.loads(line)
                line_count += 1
                seen_ids.add(rec["source_event_id"])
        self.assertEqual(line_count, expected_total)
        self.assertEqual(len(seen_ids), expected_total)

        # Verify 2026 is explicitly marked partial with cutoff
        y2026 = audit["yearly_trends_by_region"]["2026"]
        self.assertTrue(y2026["is_partial"])
        self.assertEqual(y2026["cutoff_utc"], "2026-12-15T16:17:11.230Z")


if __name__ == "__main__":
    unittest.main(verbosity=2)
