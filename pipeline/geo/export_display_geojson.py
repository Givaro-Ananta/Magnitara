"""Export simplified display-only GeoJSON of Nusantara regions from Natural Earth 1:10m.

Natural Earth vector data is in the Public Domain (https://www.naturalearthdata.com/about/terms-of-use/)
and may be freely redistributed in the public dashboard without external license restrictions.
All actual spatial classification remains backend/PostGIS ST_Covers.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.common.contract import load_rules

NATURAL_EARTH_SOURCE = "Natural Earth 1:10m Cultural Vectors (Admin-1 States/Provinces & Admin-0 Countries)"
NATURAL_EARTH_LICENSE = "Public Domain (https://www.naturalearthdata.com/about/terms-of-use/)"
NATURAL_EARTH_ATTRIBUTION = "Made with Natural Earth. Free vector and raster map data @ naturalearthdata.com."

# Mapping from Natural Earth Admin-1 ISO 3166-2 codes to Magnitara's 7 Indonesian island groups.
NATURAL_EARTH_IDN_PROVINCE_GROUPS: dict[str, str] = {
    # Sumatra
    "ID-AC": "Sumatra",
    "ID-SU": "Sumatra",
    "ID-SB": "Sumatra",
    "ID-RI": "Sumatra",
    "ID-KR": "Sumatra",
    "ID-JA": "Sumatra",
    "ID-SS": "Sumatra",
    "ID-BB": "Sumatra",
    "ID-BE": "Sumatra",
    "ID-LA": "Sumatra",
    # Jawa
    "ID-BT": "Jawa",
    "ID-JK": "Jawa",
    "ID-JB": "Jawa",
    "ID-JT": "Jawa",
    "ID-YO": "Jawa",
    "ID-JI": "Jawa",
    # Kalimantan (Natural Earth 10m includes Kalimantan Utara inside ID-KI; ID-KU listed for forward compatibility)
    "ID-KB": "Kalimantan",
    "ID-KT": "Kalimantan",
    "ID-KS": "Kalimantan",
    "ID-KI": "Kalimantan",
    "ID-KU": "Kalimantan",
    # Sulawesi
    "ID-SA": "Sulawesi",
    "ID-GO": "Sulawesi",
    "ID-ST": "Sulawesi",
    "ID-SR": "Sulawesi",
    "ID-SN": "Sulawesi",
    "ID-SG": "Sulawesi",
    # Bali–Nusa Tenggara
    "ID-BA": "Bali–Nusa Tenggara",
    "ID-NB": "Bali–Nusa Tenggara",
    "ID-NT": "Bali–Nusa Tenggara",
    # Maluku
    "ID-MA": "Maluku",
    "ID-MU": "Maluku",
    # Papua (includes pemekaran codes for forward compatibility with newer Natural Earth releases)
    "ID-PA": "Papua",
    "ID-PB": "Papua",
    "ID-PP": "Papua",
    "ID-PT": "Papua",
    "ID-PS": "Papua",
    "ID-PE": "Papua",
    "ID-PD": "Papua",
}

NATURAL_EARTH_IDN_NAME_FALLBACK: dict[str, str] = {
    "aceh": "Sumatra",
    "sumatera utara": "Sumatra",
    "north sumatra": "Sumatra",
    "sumatera barat": "Sumatra",
    "west sumatra": "Sumatra",
    "riau": "Sumatra",
    "kepulauan riau": "Sumatra",
    "riau islands": "Sumatra",
    "jambi": "Sumatra",
    "sumatera selatan": "Sumatra",
    "south sumatra": "Sumatra",
    "bangka-belitung": "Sumatra",
    "bangka belitung": "Sumatra",
    "bengkulu": "Sumatra",
    "lampung": "Sumatra",
    "banten": "Jawa",
    "jakarta raya": "Jawa",
    "dki jakarta": "Jawa",
    "jawa barat": "Jawa",
    "west java": "Jawa",
    "jawa tengah": "Jawa",
    "central java": "Jawa",
    "yogyakarta": "Jawa",
    "jawa timur": "Jawa",
    "east java": "Jawa",
    "kalimantan barat": "Kalimantan",
    "kalimantan tengah": "Kalimantan",
    "kalimantan selatan": "Kalimantan",
    "kalimantan timur": "Kalimantan",
    "kalimantan utara": "Kalimantan",
    "sulawesi utara": "Sulawesi",
    "gorontalo": "Sulawesi",
    "sulawesi tengah": "Sulawesi",
    "sulawesi barat": "Sulawesi",
    "sulawesi selatan": "Sulawesi",
    "sulawesi tenggara": "Sulawesi",
    "bali": "Bali–Nusa Tenggara",
    "nusa tenggara barat": "Bali–Nusa Tenggara",
    "nusa tenggara timur": "Bali–Nusa Tenggara",
    "maluku": "Maluku",
    "maluku utara": "Maluku",
    "papua": "Papua",
    "papua barat": "Papua",
    "papua barat daya": "Papua",
    "papua tengah": "Papua",
    "papua pegunungan": "Papua",
    "papua selatan": "Papua",
}

EXPECTED_DISPLAY_GROUPS: tuple[str, ...] = (
    "Bali–Nusa Tenggara",
    "Jawa",
    "Kalimantan",
    "Maluku",
    "Negara tetangga",
    "Papua",
    "Sulawesi",
    "Sumatra",
)


def resolve_idn_region_group(iso_3166_2: str | None, name: str | None = None) -> str | None:
    """Resolve a Natural Earth Indonesia admin-1 feature to one of the 7 island groups."""
    if iso_3166_2:
        code = iso_3166_2.strip().upper()
        if code in NATURAL_EARTH_IDN_PROVINCE_GROUPS:
            return NATURAL_EARTH_IDN_PROVINCE_GROUPS[code]
    if name:
        key = name.strip().lower()
        if key in NATURAL_EARTH_IDN_NAME_FALLBACK:
            return NATURAL_EARTH_IDN_NAME_FALLBACK[key]
    return None


def _round_coords(obj: Any, ndigits: int = 4) -> Any:
    if isinstance(obj, list):
        if obj and isinstance(obj[0], (int, float)):
            return [round(float(obj[0]), ndigits), round(float(obj[1]), ndigits)]
        return [_round_coords(item, ndigits) for item in obj]
    return obj


def _open_ogr_path(path: Path) -> Any:
    from osgeo import ogr

    source_str = f"/vsizip/{path}" if path.suffix.lower() == ".zip" else str(path)
    ds = ogr.Open(source_str, 0)
    if ds is None:
        raise RuntimeError(f"Unable to open Natural Earth vector dataset: {path}")
    return ds


def _get_field_ci(feat: Any, *candidates: str) -> str | None:
    defn = feat.GetDefnRef()
    name_map = {defn.GetFieldDefn(i).GetName().lower(): defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())}
    for cand in candidates:
        actual = name_map.get(cand.lower())
        if actual is not None:
            val = feat.GetField(actual)
            if val is not None and str(val).strip():
                return str(val).strip()
    return None


def _make_bbox_geometry(bbox: dict[str, float]) -> Any:
    from osgeo import ogr

    ring = ogr.Geometry(ogr.wkbLinearRing)
    min_lon, max_lon = float(bbox["min_lon"]), float(bbox["max_lon"])
    min_lat, max_lat = float(bbox["min_lat"]), float(bbox["max_lat"])
    ring.AddPoint_2D(min_lon, min_lat)
    ring.AddPoint_2D(max_lon, min_lat)
    ring.AddPoint_2D(max_lon, max_lat)
    ring.AddPoint_2D(min_lon, max_lat)
    ring.AddPoint_2D(min_lon, min_lat)
    poly = ogr.Geometry(ogr.wkbPolygon)
    poly.AddGeometry(ring)
    return poly


def _collect_polygons(geom: Any, min_area_deg2: float) -> list[Any]:
    from osgeo import ogr

    parts: list[Any] = []
    if geom is None or geom.IsEmpty():
        return parts

    def _walk(g: Any) -> None:
        gtype = ogr.GT_Flatten(g.GetGeometryType())
        if gtype == ogr.wkbPolygon:
            cloned = g.Clone()
            cloned.FlattenTo2D()
            if not cloned.IsEmpty() and cloned.GetArea() >= min_area_deg2:
                parts.append(cloned)
        elif gtype in (ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
            for idx in range(g.GetGeometryCount()):
                _walk(g.GetGeometryRef(idx))

    _walk(geom)
    return parts


def export_display_geojson(
    admin1_path: Path,
    admin0_path: Path,
    out_geojson: Path,
    *,
    rules_path: Path = ROOT / "config/region_mapping_v1.json",
    tolerance_deg: float = 0.005,
    min_area_deg2: float = 0.001,
    coord_precision: int = 4,
) -> dict[str, int]:
    """Build display-only GeoJSON for MapLibre from Natural Earth 1:10m vectors."""
    from osgeo import gdal, ogr

    gdal.UseExceptions()
    ogr.UseExceptions()

    rules = load_rules(rules_path)
    bbox_geom = _make_bbox_geometry(rules["bbox"])

    grouped_polygons: dict[str, list[Any]] = defaultdict(list)

    # 1. Indonesia 7 island groups from Natural Earth 1:10m Admin-1
    ds1 = _open_ogr_path(admin1_path)
    layer1 = ds1.GetLayer(0)
    unmapped_idn: list[str] = []
    for feat in layer1:
        adm0 = (_get_field_ci(feat, "adm0_a3", "iso_a3") or "").upper()
        iso2 = (_get_field_ci(feat, "iso_a2") or "").upper()
        if adm0 != "IDN" and iso2 != "ID":
            continue
        iso_3166_2 = _get_field_ci(feat, "iso_3166_2")
        name = _get_field_ci(feat, "name", "name_en")
        grp = resolve_idn_region_group(iso_3166_2, name)
        if grp is None:
            unmapped_idn.append(f"{iso_3166_2}:{name}")
            continue
        raw_geom = feat.GetGeometryRef()
        if raw_geom is None or raw_geom.IsEmpty():
            continue
        work = raw_geom.Clone()
        if not work.IsValid():
            work = work.MakeValid()
        clipped = work.Intersection(bbox_geom)
        if clipped is None or clipped.IsEmpty():
            continue
        if tolerance_deg > 0:
            clipped = clipped.SimplifyPreserveTopology(tolerance_deg)
        grouped_polygons[grp].extend(_collect_polygons(clipped, min_area_deg2))
    ds1 = None

    if unmapped_idn:
        raise ValueError(f"Unmapped Natural Earth Indonesia provinces: {unmapped_idn}")

    # 2. Neighbor countries intersecting Nusantara bbox from Natural Earth 1:10m Admin-0
    ds0 = _open_ogr_path(admin0_path)
    layer0 = ds0.GetLayer(0)
    for feat in layer0:
        adm0 = (_get_field_ci(feat, "ADM0_A3", "ISO_A3", "SOV_A3") or "").upper()
        if adm0 == "IDN":
            continue
        raw_geom = feat.GetGeometryRef()
        if raw_geom is None or raw_geom.IsEmpty() or not raw_geom.Intersects(bbox_geom):
            continue
        work = raw_geom.Clone()
        if not work.IsValid():
            work = work.MakeValid()
        clipped = work.Intersection(bbox_geom)
        if clipped is None or clipped.IsEmpty():
            continue
        if tolerance_deg > 0:
            clipped = clipped.SimplifyPreserveTopology(tolerance_deg)
        grouped_polygons["Negara tetangga"].extend(_collect_polygons(clipped, min_area_deg2))
    ds0 = None

    features: list[dict[str, Any]] = []
    total_polygons = 0
    for grp in EXPECTED_DISPLAY_GROUPS:
        polys = grouped_polygons.get(grp, [])
        if not polys:
            raise RuntimeError(f"Expected display group has no polygons: {grp}")
        mp = ogr.Geometry(ogr.wkbMultiPolygon)
        for poly in polys:
            mp.AddGeometry(poly)
        total_polygons += mp.GetGeometryCount()
        geom_json = json.loads(mp.ExportToJson())
        geom_json["coordinates"] = _round_coords(geom_json["coordinates"], coord_precision)
        features.append(
            {
                "type": "Feature",
                "properties": {
                    "region_group": grp,
                    "is_indonesia": grp != "Negara tetangga",
                },
                "geometry": geom_json,
            }
        )

    out_geojson.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "type": "FeatureCollection",
        "name": "nusantara_regions_simplified",
        "metadata": {
            "source": NATURAL_EARTH_SOURCE,
            "license": NATURAL_EARTH_LICENSE,
            "attribution": NATURAL_EARTH_ATTRIBUTION,
            "crs": rules.get("crs", "EPSG:4326"),
            "bbox": rules["bbox"],
            "tolerance_deg": tolerance_deg,
            "purpose": "Public display basemap & choropleth only; backend spatial classification runs in PostGIS.",
        },
        "features": features,
    }
    out_geojson.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    return {
        "features": len(features),
        "polygons": total_polygons,
        "bytes": out_geojson.stat().st_size,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export simplified display GeoJSON for MapLibre from Natural Earth 1:10m (Public Domain)"
    )
    parser.add_argument(
        "--admin1",
        type=Path,
        default=ROOT / "data/raw/natural_earth/ne_10m_admin_1_states_provinces.zip",
        help="Path to Natural Earth 1:10m Admin-1 (.zip, .shp, or .geojson)",
    )
    parser.add_argument(
        "--admin0",
        type=Path,
        default=ROOT / "data/raw/natural_earth/ne_10m_admin_0_countries.zip",
        help="Path to Natural Earth 1:10m Admin-0 (.zip, .shp, or .geojson)",
    )
    parser.add_argument("--rules", type=Path, default=ROOT / "config/region_mapping_v1.json")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "services/dashboard/public/geo/nusantara_regions_simplified.geojson",
    )
    parser.add_argument("--tolerance", type=float, default=0.005)
    parser.add_argument("--min-area", type=float, default=0.001)
    args = parser.parse_args()

    res = export_display_geojson(
        args.admin1,
        args.admin0,
        args.out,
        rules_path=args.rules,
        tolerance_deg=args.tolerance,
        min_area_deg2=args.min_area,
    )
    print(
        f"Exported Natural Earth display GeoJSON: {res['features']} features, "
        f"{res['polygons']} polygons, {res['bytes'] / 1024:.1f} KB"
    )


if __name__ == "__main__":
    main()
