"""Deterministic spatial region classification and conservation audit for Magnitara."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from osgeo import gdal, ogr

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.common.contract import is_in_bbox, load_rules

gdal.UseExceptions()
ogr.UseExceptions()


@dataclass
class PreparedRegion:
    priority: int
    region_code: str
    country_iso: str
    region_name: str
    region_group: str
    min_x: float
    max_x: float
    min_y: float
    max_y: float
    geom: ogr.Geometry
    prepared: Any


class SpatialRegionClassifier:
    """Deterministic point-in-polygon classifier matching PostGIS ST_Covers + tie-break order."""

    def __init__(self, reference_gpkg: str | Path, rules: dict[str, Any]) -> None:
        self.rules = rules
        self.bbox = rules["bbox"]
        self.regions: list[PreparedRegion] = []

        ds = ogr.Open(str(reference_gpkg), 0)
        if ds is None:
            raise RuntimeError(f"Unable to open reference GeoPackage: {reference_gpkg}")
        layer = ds.GetLayerByName("reference_regions")
        if layer is None:
            raise RuntimeError("Missing layer 'reference_regions' in reference GeoPackage")

        for feat in layer:
            geom = feat.GetGeometryRef().Clone()
            min_x, max_x, min_y, max_y = geom.GetEnvelope()
            self.regions.append(
                PreparedRegion(
                    priority=int(feat.GetField("priority")),
                    region_code=str(feat.GetField("region_code")),
                    country_iso=str(feat.GetField("country_iso")),
                    region_name=str(feat.GetField("region_name")),
                    region_group=str(feat.GetField("region_group")),
                    min_x=min_x,
                    max_x=max_x,
                    min_y=min_y,
                    max_y=max_y,
                    geom=geom,
                    prepared=geom.CreatePreparedGeometry(),
                )
            )
        ds = None
        # Enforce deterministic tie-break order regardless of file storage order
        self.regions.sort(key=lambda r: (r.priority, r.region_code))

    def classify_point(self, lat: float | None, lon: float | None, *, collect_matches: bool = False) -> dict[str, Any]:
        if lat is None or lon is None or not (math.isfinite(lat) and math.isfinite(lon)):
            return {
                "region_group": "Tidak terpetakan",
                "region_code": "INVALID_COORDS",
                "region_name": None,
                "country_iso": None,
                "match_count": 0,
                "tie_break_applied": False,
            }

        if not is_in_bbox(lat, lon, self.bbox):
            return {
                "region_group": "Tidak terpetakan",
                "region_code": "OUT_OF_BBOX",
                "region_name": None,
                "country_iso": None,
                "match_count": 0,
                "tie_break_applied": False,
            }

        pt = ogr.Geometry(ogr.wkbPoint)
        pt.AddPoint_2D(lon, lat)

        matches: list[PreparedRegion] = []
        for reg in self.regions:
            if not (reg.min_x <= lon <= reg.max_x and reg.min_y <= lat <= reg.max_y):
                continue
            # For Polygon/MultiPolygon vs Point, Intersects is mathematically identical to ST_Covers
            if reg.prepared.Intersects(pt):
                matches.append(reg)
                if not collect_matches:
                    break

        if not matches:
            return {
                "region_group": "Lepas pantai",
                "region_code": "OFFSHORE",
                "region_name": "Lepas pantai",
                "country_iso": None,
                "match_count": 0,
                "tie_break_applied": False,
            }

        winner = matches[0]
        return {
            "region_group": winner.region_group,
            "region_code": winner.region_code,
            "region_name": winner.region_name,
            "country_iso": winner.country_iso,
            "match_count": len(matches),
            "tie_break_applied": len(matches) > 1,
        }


def compute_degree_grid(records: list[dict[str, Any]], bbox: dict[str, float], step_deg: int) -> dict[str, Any]:
    min_lon, max_lon = bbox["min_lon"], bbox["max_lon"]
    min_lat, max_lat = bbox["min_lat"], bbox["max_lat"]
    n_lon = int((max_lon - min_lon) / step_deg)
    n_lat = int((max_lat - min_lat) / step_deg)
    total_cells = n_lon * n_lat
    counts: Counter[tuple[int, int]] = Counter()

    for r in records:
        ix = min(int((r["lon"] - min_lon) // step_deg), n_lon - 1)
        iy = min(int((r["lat"] - min_lat) // step_deg), n_lat - 1)
        counts[(ix, iy)] += 1

    occupied = len(counts)
    empty = total_cells - occupied
    singletons = sum(1 for c in counts.values() if c == 1)
    return {
        "step_deg": step_deg,
        "total_cells": total_cells,
        "occupied_cells": occupied,
        "empty_cells": empty,
        "empty_pct": round(100.0 * empty / total_cells, 2),
        "singleton_cells": singletons,
        "max_events_per_cell": max(counts.values()) if counts else 0,
        "total_events_conserved": sum(counts.values()),
    }


def classify_dataset(
    normalized_jsonl: Path,
    reference_gpkg: Path,
    rules_path: Path,
    out_classified: Path,
    out_audit: Path,
    *,
    reference_version: str = "gadm41-nusantara-v1",
) -> dict[str, Any]:
    rules = load_rules(rules_path)
    classifier = SpatialRegionClassifier(reference_gpkg, rules)

    classified_records: list[dict[str, Any]] = []
    region_counts: Counter[str] = Counter()
    province_counts: Counter[str] = Counter()
    neighbor_counts: Counter[str] = Counter()
    yearly_by_region: dict[str, Counter[str]] = defaultdict(Counter)
    mag_counts: Counter[str] = Counter()
    depth_counts: Counter[str] = Counter()
    tie_break_events: list[str] = []

    with open(normalized_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            res = classifier.classify_point(rec["lat"], rec["lon"], collect_matches=True)
            out_rec = {
                **rec,
                "region_group": res["region_group"],
                "region_code": res["region_code"],
                "region_name": res["region_name"],
                "country_iso": res["country_iso"],
                "reference_version": reference_version,
                "rules_version": rules["version"],
            }
            classified_records.append(out_rec)

            grp = res["region_group"]
            region_counts[grp] += 1
            yearly_by_region[rec["event_time_utc"][:4]][grp] += 1
            mag_counts[rec["mag_band"]] += 1
            depth_counts[rec["depth_band"]] += 1

            if res["country_iso"] == "IDN":
                province_counts[f"{res['region_code']} ({res['region_name']})"] += 1
            elif grp == "Negara tetangga":
                neighbor_counts[f"{res['region_code']} ({res['region_name']})"] += 1
            if res["tie_break_applied"]:
                tie_break_events.append(rec["source_event_id"])

    total_events = len(classified_records)
    sum_regions = sum(region_counts.values())
    if sum_regions != total_events:
        raise RuntimeError(f"Conservation failure: regions={sum_regions}, total={total_events}")

    out_classified.parent.mkdir(parents=True, exist_ok=True)
    out_audit.parent.mkdir(parents=True, exist_ok=True)
    with open(out_classified, "w", encoding="utf-8") as f:
        for rec in classified_records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    idn_groups = [
        "Sumatra",
        "Jawa",
        "Kalimantan",
        "Sulawesi",
        "Bali–Nusa Tenggara",
        "Maluku",
        "Papua",
    ]
    all_categories = rules["spatial_rules"]["categories"]

    ranking_all = sorted(
        [
            {
                "region_group": cat,
                "count": region_counts.get(cat, 0),
                "proportion_pct": round(100.0 * region_counts.get(cat, 0) / total_events, 2) if total_events else 0.0,
            }
            for cat in all_categories
        ],
        key=lambda x: (-x["count"], x["region_group"]),
    )

    idn_mainland_total = sum(region_counts.get(g, 0) for g in idn_groups)
    ranking_idn_mainland = sorted(
        [
            {
                "region_group": g,
                "count": region_counts.get(g, 0),
                "pct_of_idn_mainland": round(100.0 * region_counts.get(g, 0) / idn_mainland_total, 2)
                if idn_mainland_total
                else 0.0,
                "pct_of_all_catalog": round(100.0 * region_counts.get(g, 0) / total_events, 2)
                if total_events
                else 0.0,
            }
            for g in idn_groups
        ],
        key=lambda x: (-x["count"], x["region_group"]),
    )

    audit = {
        "reference_version": reference_version,
        "rules_version": rules["version"],
        "total_events": total_events,
        "conservation_check": {
            "sum_all_region_groups": sum_regions,
            "exact_match": sum_regions == total_events,
            "sum_magnitude_bands": sum(mag_counts.values()),
            "sum_depth_bands": sum(depth_counts.values()),
            "tie_break_events_count": len(tie_break_events),
        },
        "ranking_all_categories": ranking_all,
        "indonesia_mainland_summary": {
            "note": "Hanya episenter di dalam poligon daratan Indonesia (GADM v4.1); tidak termasuk gempa lepas pantai.",
            "total_idn_mainland_events": idn_mainland_total,
            "pct_of_all_catalog": round(100.0 * idn_mainland_total / total_events, 2) if total_events else 0.0,
            "ranking_7_groups": ranking_idn_mainland,
            "top_provinces": dict(province_counts.most_common(15)),
        },
        "neighbor_countries_breakdown": dict(neighbor_counts.most_common()),
        "magnitude_bands": dict(mag_counts),
        "depth_bands": dict(depth_counts),
        "yearly_trends_by_region": {
            year: {
                "is_partial": int(year) == rules["catalog_filter"]["partial_year"],
                "cutoff_utc": rules["catalog_filter"]["snapshot_cutoff_utc"]
                if int(year) == rules["catalog_filter"]["partial_year"]
                else None,
                "total": sum(cnts.values()),
                "by_region": dict(cnts),
            }
            for year, cnts in sorted(yearly_by_region.items())
        },
        "historical_grids": {
            "grid_2deg": compute_degree_grid(classified_records, rules["bbox"], 2),
            "grid_4deg": compute_degree_grid(classified_records, rules["bbox"], 4),
        },
    }

    with open(out_audit, "w", encoding="utf-8") as f:
        json.dump(audit, f, indent=2, ensure_ascii=False)
        f.write("\n")

    return audit


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify normalized USGS events against GADM v4.1 Nusantara")
    parser.add_argument("--input", type=Path, default=ROOT / "data/curated/usgs_2016_2026_normalized.jsonl")
    parser.add_argument("--reference", type=Path, default=ROOT / "data/reference/gadm41_nusantara_v1.gpkg")
    parser.add_argument("--rules", type=Path, default=ROOT / "config/region_mapping_v1.json")
    parser.add_argument("--out-classified", type=Path, default=ROOT / "data/curated/events_classified_v1.jsonl")
    parser.add_argument("--out-audit", type=Path, default=ROOT / "data/curated/classification_audit_v1.json")
    args = parser.parse_args()

    audit = classify_dataset(
        args.input,
        args.reference,
        args.rules,
        args.out_classified,
        args.out_audit,
    )
    print(f"Classified {audit['total_events']} events | conservation={audit['conservation_check']['exact_match']}")
    for row in audit["ranking_all_categories"]:
        print(f"  {row['region_group']:20s}: {row['count']:5d} ({row['proportion_pct']:5.2f}%)")


if __name__ == "__main__":
    main()
