"""Export simplified display-only GeoJSON of GADM v4.1 Nusantara regions for MapLibre choropleth.

All actual spatial classification remains backend/PostGIS ST_Covers on full-resolution GADM v4.1.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from osgeo import gdal, ogr

ROOT = Path(__file__).resolve().parents[2]
gdal.UseExceptions()
ogr.UseExceptions()


def export_display_geojson(
    reference_gpkg: Path,
    out_geojson: Path,
    *,
    tolerance_deg: float = 0.03,
) -> dict[str, int]:
    ds = ogr.Open(str(reference_gpkg), 0)
    if ds is None:
        raise RuntimeError(f"Unable to open {reference_gpkg}")
    layer = ds.GetLayerByName("reference_regions")

    grouped: dict[str, list[ogr.Geometry]] = defaultdict(list)
    is_idn: dict[str, bool] = {}

    for feat in layer:
        grp = str(feat.GetField("region_group"))
        iso = str(feat.GetField("country_iso"))
        g = feat.GetGeometryRef().SimplifyPreserveTopology(tolerance_deg)
        if g is None or g.IsEmpty():
            continue
        grouped[grp].append(g)
        is_idn[grp] = iso == "IDN"

    ds = None

    features = []
    for grp, geoms in sorted(grouped.items()):
        mp = ogr.Geometry(ogr.wkbMultiPolygon)
        for g in geoms:
            t = ogr.GT_Flatten(g.GetGeometryType())
            if t == ogr.wkbPolygon:
                if g.GetArea() >= 0.002:
                    mp.AddGeometry(g)
            elif t in (ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
                for i in range(g.GetGeometryCount()):
                    sub = g.GetGeometryRef(i)
                    if ogr.GT_Flatten(sub.GetGeometryType()) == ogr.wkbPolygon and sub.GetArea() >= 0.002:
                        mp.AddGeometry(sub)
        if mp.GetGeometryCount() == 0:
            continue
        geom_json = json.loads(mp.ExportToJson())
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "region_group": grp,
                    "is_indonesia": is_idn[grp],
                },
                "geometry": geom_json,
            }
        )

    out_geojson.parent.mkdir(parents=True, exist_ok=True)
    payload = {"type": "FeatureCollection", "features": features}
    out_geojson.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return {"features": len(features), "bytes": out_geojson.stat().st_size}


def main() -> None:
    parser = argparse.ArgumentParser(description="Export simplified display GeoJSON for MapLibre")
    parser.add_argument("--reference", type=Path, default=ROOT / "data/reference/gadm41_nusantara_v1.gpkg")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "services/dashboard/public/geo/nusantara_regions_simplified.geojson",
    )
    parser.add_argument("--tolerance", type=float, default=0.03)
    args = parser.parse_args()

    res = export_display_geojson(args.reference, args.out, tolerance_deg=args.tolerance)
    print(f"Exported display GeoJSON: {res['features']} features, {res['bytes'] / 1024:.1f} KB")


if __name__ == "__main__":
    main()
