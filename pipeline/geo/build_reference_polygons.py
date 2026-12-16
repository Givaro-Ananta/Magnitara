"""Extract, clip, validate, and freeze GADM v4.1 reference polygons for Magnitara."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from osgeo import gdal, ogr, osr

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.common.contract import load_rules

gdal.UseExceptions()
ogr.UseExceptions()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_bbox_geometry(bbox: dict[str, float]) -> ogr.Geometry:
    ring = ogr.Geometry(ogr.wkbLinearRing)
    min_lon, max_lon = bbox["min_lon"], bbox["max_lon"]
    min_lat, max_lat = bbox["min_lat"], bbox["max_lat"]
    ring.AddPoint_2D(min_lon, min_lat)
    ring.AddPoint_2D(max_lon, min_lat)
    ring.AddPoint_2D(max_lon, max_lat)
    ring.AddPoint_2D(min_lon, max_lat)
    ring.AddPoint_2D(min_lon, min_lat)
    poly = ogr.Geometry(ogr.wkbPolygon)
    poly.AddGeometry(ring)
    return poly


def to_multipolygon(geom: ogr.Geometry | None) -> ogr.Geometry | None:
    """Recursively collect polygonal parts into a clean 2D MultiPolygon."""
    if geom is None or geom.IsEmpty():
        return None
    flat_type = ogr.GT_Flatten(geom.GetGeometryType())
    mp = ogr.Geometry(ogr.wkbMultiPolygon)

    def _collect(g: ogr.Geometry) -> None:
        t = ogr.GT_Flatten(g.GetGeometryType())
        if t == ogr.wkbPolygon:
            cloned = g.Clone()
            cloned.FlattenTo2D()
            if not cloned.IsEmpty() and cloned.GetArea() > 0:
                mp.AddGeometry(cloned)
        elif t in (ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
            for i in range(g.GetGeometryCount()):
                _collect(g.GetGeometryRef(i))

    if flat_type in (ogr.wkbPolygon, ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
        _collect(geom)

    if mp.GetGeometryCount() == 0:
        return None
    return mp


def ensure_valid_multipolygon(geom: ogr.Geometry) -> tuple[ogr.Geometry | None, bool]:
    repaired = False
    work = geom
    if not work.IsValid():
        work = work.MakeValid()
        repaired = True
    mp = to_multipolygon(work)
    if mp is None:
        return None, repaired
    if not mp.IsValid():
        mp = to_multipolygon(mp.MakeValid())
        repaired = True
    if mp is None or not mp.IsValid():
        raise ValueError("Failed to produce valid MultiPolygon geometry")
    return mp, repaired


def build_reference_polygons(
    gadm_gpkg: Path,
    rules_path: Path,
    out_gpkg: Path,
    out_manifest: Path,
    *,
    reference_version: str = "gadm41-nusantara-v1",
    force: bool = False,
) -> dict[str, Any]:
    if out_manifest.exists() and not force:
        raise FileExistsError(
            f"Frozen reference manifest already exists at {out_manifest}. Pass --force to overwrite."
        )

    rules = load_rules(rules_path)
    bbox = rules["bbox"]
    bbox_geom = make_bbox_geometry(bbox)
    idn_map: dict[str, dict[str, str]] = rules["indonesia_provinces"]

    src_ds = ogr.Open(str(gadm_gpkg), 0)
    if src_ds is None:
        raise RuntimeError(f"Unable to open {gadm_gpkg}")

    records: list[dict[str, Any]] = []
    repaired_geometries: list[str] = []

    adm1 = src_ds.GetLayerByName("ADM_1")
    adm1.SetAttributeFilter("GID_0 = 'IDN'")
    seen_idn: set[str] = set()

    for feat in adm1:
        gid_1 = feat.GetField("GID_1")
        name_1 = feat.GetField("NAME_1")
        if gid_1 not in idn_map:
            raise ValueError(f"Unmapped Indonesian province in GADM ADM_1: {gid_1} ({name_1})")
        seen_idn.add(gid_1)

        raw_geom = feat.GetGeometryRef()
        valid_mp, repaired = ensure_valid_multipolygon(raw_geom)
        if valid_mp is None:
            raise ValueError(f"Empty geometry for {gid_1}")
        if not valid_mp.Intersects(bbox_geom):
            raise ValueError(f"Indonesian province {gid_1} does not intersect project bbox")

        clipped_raw = valid_mp.Intersection(bbox_geom)
        clipped_mp, repaired_clip = ensure_valid_multipolygon(clipped_raw)
        if clipped_mp is None:
            raise ValueError(f"Empty clipped geometry for {gid_1}")
        if repaired or repaired_clip:
            repaired_geometries.append(gid_1)

        records.append(
            {
                "priority": 1,
                "region_code": gid_1,
                "country_iso": "IDN",
                "region_name": name_1,
                "region_group": idn_map[gid_1]["region_group"],
                "source_layer": "ADM_1",
                "geom": clipped_mp,
                "part_count": clipped_mp.GetGeometryCount(),
            }
        )

    missing_provinces = sorted(set(idn_map.keys()) - seen_idn)
    if missing_provinces:
        raise ValueError(f"Mapped provinces missing from GADM ADM_1: {missing_provinces}")

    adm0 = src_ds.GetLayerByName("ADM_0")
    adm0.SetAttributeFilter("GID_0 <> 'IDN'")
    adm0.SetSpatialFilter(bbox_geom)

    neighbors_included: list[dict[str, Any]] = []
    neighbors_skipped_bbox_only: list[str] = []

    for feat in adm0:
        gid_0 = feat.GetField("GID_0")
        country = feat.GetField("COUNTRY")
        raw_geom = feat.GetGeometryRef()
        valid_mp, repaired = ensure_valid_multipolygon(raw_geom)
        if valid_mp is None:
            continue

        if not valid_mp.Intersects(bbox_geom):
            neighbors_skipped_bbox_only.append(gid_0)
            continue

        clipped_raw = valid_mp.Intersection(bbox_geom)
        clipped_mp, repaired_clip = ensure_valid_multipolygon(clipped_raw)
        if clipped_mp is None:
            neighbors_skipped_bbox_only.append(gid_0)
            continue
        if repaired or repaired_clip:
            repaired_geometries.append(gid_0)

        records.append(
            {
                "priority": 2,
                "region_code": gid_0,
                "country_iso": gid_0,
                "region_name": country,
                "region_group": "Negara tetangga",
                "source_layer": "ADM_0",
                "geom": clipped_mp,
                "part_count": clipped_mp.GetGeometryCount(),
            }
        )
        neighbors_included.append(
            {
                "region_code": gid_0,
                "country": country,
                "polygon_parts_in_bbox": clipped_mp.GetGeometryCount(),
            }
        )

    # Sort deterministically: Indonesia (priority=1) -> Negara tetangga (priority=2), then region_code ASC
    records.sort(key=lambda r: (r["priority"], r["region_code"]))

    out_gpkg.parent.mkdir(parents=True, exist_ok=True)
    out_manifest.parent.mkdir(parents=True, exist_ok=True)
    if out_gpkg.exists():
        out_gpkg.unlink()

    driver = ogr.GetDriverByName("GPKG")
    dst_ds = driver.CreateDataSource(str(out_gpkg))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)

    out_layer = dst_ds.CreateLayer("reference_regions", srs=srs, geom_type=ogr.wkbMultiPolygon)
    for name, ftype, width in (
        ("region_code", ogr.OFTString, 32),
        ("country_iso", ogr.OFTString, 16),
        ("region_name", ogr.OFTString, 64),
        ("region_group", ogr.OFTString, 32),
        ("priority", ogr.OFTInteger, 0),
        ("source_layer", ogr.OFTString, 16),
        ("rules_version", ogr.OFTString, 32),
    ):
        fld = ogr.FieldDefn(name, ftype)
        if width:
            fld.SetWidth(width)
        out_layer.CreateField(fld)

    layer_defn = out_layer.GetLayerDefn()
    for rec in records:
        f = ogr.Feature(layer_defn)
        f.SetField("region_code", rec["region_code"])
        f.SetField("country_iso", rec["country_iso"])
        f.SetField("region_name", rec["region_name"])
        f.SetField("region_group", rec["region_group"])
        f.SetField("priority", rec["priority"])
        f.SetField("source_layer", rec["source_layer"])
        f.SetField("rules_version", rules["version"])
        f.SetGeometry(rec["geom"])
        out_layer.CreateFeature(f)

    dst_ds.FlushCache()
    dst_ds = None
    src_ds = None

    verify_ds = ogr.Open(str(out_gpkg), 0)
    verify_layer = verify_ds.GetLayerByName("reference_regions")
    invalid_after_write = 0
    written_count = 0
    for f in verify_layer:
        written_count += 1
        if not f.GetGeometryRef().IsValid():
            invalid_after_write += 1
    verify_ds = None
    if invalid_after_write > 0 or written_count != len(records):
        raise RuntimeError(
            f"Verification failed: written={written_count}, expected={len(records)}, invalid={invalid_after_write}"
        )

    manifest = {
        "reference_version": reference_version,
        "rules_version": rules["version"],
        "frozen_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
        "source_gpkg": {
            "path": str(gadm_gpkg.relative_to(ROOT)),
            "bytes": gadm_gpkg.stat().st_size,
            "note": "GADM v4.1 global levels GeoPackage (checksum of derived Nusantara reference recorded below)",
        },
        "output_gpkg": {
            "path": str(out_gpkg.relative_to(ROOT)),
            "bytes": out_gpkg.stat().st_size,
            "sha256": file_sha256(out_gpkg),
            "layer": "reference_regions",
            "crs": "EPSG:4326",
            "bbox_clipped": bbox,
        },
        "validation": {
            "total_regions": len(records),
            "indonesia_provinces_count": len(seen_idn),
            "neighbor_countries_count": len(neighbors_included),
            "repaired_during_extraction": sorted(set(repaired_geometries)),
            "invalid_after_write": invalid_after_write,
            "skipped_rtree_candidates_outside_bbox": sorted(neighbors_skipped_bbox_only),
        },
        "indonesia_provinces": sorted(
            [
                {
                    "region_code": r["region_code"],
                    "region_name": r["region_name"],
                    "region_group": r["region_group"],
                    "polygon_parts": r["part_count"],
                }
                for r in records
                if r["country_iso"] == "IDN"
            ],
            key=lambda x: x["region_code"],
        ),
        "neighbor_countries": sorted(neighbors_included, key=lambda x: x["region_code"]),
    }

    with open(out_manifest, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Build frozen GADM v4.1 Nusantara reference GeoPackage")
    parser.add_argument("--gadm", type=Path, default=ROOT / "data/raw/gadm/gadm_410-levels.gpkg")
    parser.add_argument("--rules", type=Path, default=ROOT / "config/region_mapping_v1.json")
    parser.add_argument("--out-gpkg", type=Path, default=ROOT / "data/reference/gadm41_nusantara_v1.gpkg")
    parser.add_argument("--out-manifest", type=Path, default=ROOT / "data/manifests/gadm41_reference_v1.json")
    parser.add_argument("--version", default="gadm41-nusantara-v1")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    manifest = build_reference_polygons(
        args.gadm,
        args.rules,
        args.out_gpkg,
        args.out_manifest,
        reference_version=args.version,
        force=args.force,
    )
    v = manifest["validation"]
    out = manifest["output_gpkg"]
    print(
        f"Reference built: {manifest['reference_version']} | "
        f"size={out['bytes'] / (1024 * 1024):.2f} MB | "
        f"IDN={v['indonesia_provinces_count']} | neighbors={v['neighbor_countries_count']} | "
        f"repaired={len(v['repaired_during_extraction'])} | invalid={v['invalid_after_write']}"
    )


if __name__ == "__main__":
    main()
