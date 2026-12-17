"""Freeze and audit raw USGS GeoJSON archive into normalized JSONL + manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.common.contract import (
    CONTRACT_FIELDS,
    epoch_ms_to_iso_utc,
    load_rules,
    normalize_usgs_feature,
)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def freeze_usgs_snapshot(
    raw_path: Path,
    rules_path: Path,
    out_normalized: Path,
    out_quarantine: Path,
    out_manifest: Path,
    *,
    snapshot_version: str = "usgs-2006-2026-v2",
    force: bool = False,
) -> dict[str, Any]:
    if out_manifest.exists() and not force:
        raise FileExistsError(
            f"Frozen manifest already exists at {out_manifest}. Pass --force to overwrite."
        )

    rules = load_rules(rules_path)
    raw_sha256 = file_sha256(raw_path)
    raw_bytes = raw_path.stat().st_size

    with open(raw_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    meta = payload.get("metadata", {})
    features = payload.get("features", [])
    metadata_count = meta.get("count")
    if metadata_count != len(features):
        raise ValueError(
            f"Metadata count ({metadata_count}) does not match features length ({len(features)})"
        )

    ingested_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    source_generated_utc = epoch_ms_to_iso_utc(meta.get("generated"))

    normalized: list[dict[str, Any]] = []
    quarantined: list[dict[str, Any]] = []
    seen_event_ids: set[str] = set()
    seen_versions: set[tuple[str, str | None, str]] = set()
    duplicate_event_ids = 0
    duplicate_versions = 0

    for feat in features:
        rec, q = normalize_usgs_feature(
            feat,
            source=rules["catalog_filter"]["source"],
            mode="batch",
            ingested_at_utc=ingested_at_utc,
            rules=rules,
        )
        if q is not None:
            quarantined.append(q)
            continue
        assert rec is not None
        eid = rec["source_event_id"]
        ver_key = (eid, rec["source_updated_at"], rec["payload_hash"])
        if ver_key in seen_versions:
            duplicate_versions += 1
            continue
        seen_versions.add(ver_key)
        if eid in seen_event_ids:
            duplicate_event_ids += 1
        seen_event_ids.add(eid)
        normalized.append(rec)

    out_normalized.parent.mkdir(parents=True, exist_ok=True)
    out_quarantine.parent.mkdir(parents=True, exist_ok=True)
    out_manifest.parent.mkdir(parents=True, exist_ok=True)

    with open(out_normalized, "w", encoding="utf-8") as f:
        for rec in normalized:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    with open(out_quarantine, "w", encoding="utf-8") as f:
        for q in quarantined:
            f.write(json.dumps(q, ensure_ascii=False) + "\n")

    null_counts = {
        field: sum(1 for r in normalized if r[field] is None)
        for field in CONTRACT_FIELDS
    }
    mags = [r["magnitude"] for r in normalized if r["magnitude"] is not None]
    depths = [r["depth_km"] for r in normalized if r["depth_km"] is not None]
    years = Counter(r["event_time_utc"][:4] for r in normalized)
    mag_bands = Counter(r["mag_band"] for r in normalized)
    depth_bands = Counter(r["depth_band"] for r in normalized)
    mag_types = Counter(r["magnitude_type"] for r in normalized)
    statuses = Counter(r["source_attributes"]["status"] for r in normalized)

    manifest = {
        "snapshot_version": snapshot_version,
        "rules_version": rules["version"],
        "frozen_at_utc": ingested_at_utc,
        "raw_file": {
            "path": str(raw_path.relative_to(ROOT)),
            "bytes": raw_bytes,
            "sha256": raw_sha256,
            "source_api": meta.get("api"),
            "source_status": meta.get("status"),
            "source_url_query": meta.get("url"),
            "source_generated_epoch_ms": meta.get("generated"),
            "source_generated_utc": source_generated_utc,
        },
        "filter": {
            **rules["catalog_filter"],
            "bbox": rules["bbox"],
        },
        "outputs": {
            "normalized_jsonl": str(out_normalized.relative_to(ROOT)),
            "normalized_sha256": file_sha256(out_normalized),
            "quarantine_jsonl": str(out_quarantine.relative_to(ROOT)),
            "quarantine_sha256": file_sha256(out_quarantine),
        },
        "audit": {
            "source_metadata_count": metadata_count,
            "features_count": len(features),
            "normalized_valid": len(normalized),
            "quarantined": len(quarantined),
            "unique_event_ids": len(seen_event_ids),
            "duplicate_event_ids": duplicate_event_ids,
            "duplicate_versions_dropped": duplicate_versions,
            "filter_eligible_count": sum(1 for r in normalized if r["filter_eligible"]),
            "depth_extreme_count": sum(1 for r in normalized if r["is_depth_extreme"]),
            "contract_null_counts": null_counts,
            "event_time_min_utc": min(r["event_time_utc"] for r in normalized) if normalized else None,
            "event_time_max_utc": max(r["event_time_utc"] for r in normalized) if normalized else None,
            "magnitude_stats": {
                "min": min(mags),
                "median": round(statistics.median(mags), 4),
                "max": max(mags),
            },
            "depth_km_stats": {
                "min": min(depths),
                "median": round(statistics.median(depths), 4),
                "max": max(depths),
            },
            "yearly_counts": dict(sorted(years.items())),
            "partial_year_notice": {
                "year": rules["catalog_filter"]["partial_year"],
                "is_partial": True,
                "cutoff_utc": rules["catalog_filter"]["snapshot_cutoff_utc"],
            },
            "magnitude_bands": dict(mag_bands),
            "depth_bands": dict(depth_bands),
            "magnitude_types": dict(mag_types),
            "review_statuses": dict(statuses),
        },
    }

    with open(out_manifest, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Freeze raw USGS GeoJSON snapshot")
    parser.add_argument("--raw", type=Path, default=ROOT / "data/raw/usgs/usgs_2006_2026.geojson")
    parser.add_argument("--rules", type=Path, default=ROOT / "config/region_mapping_v1.json")
    parser.add_argument("--out-normalized", type=Path, default=ROOT / "data/curated/usgs_2006_2026_normalized.jsonl")
    parser.add_argument("--out-quarantine", type=Path, default=ROOT / "data/curated/usgs_2006_2026_quarantine.jsonl")
    parser.add_argument("--out-manifest", type=Path, default=ROOT / "data/manifests/usgs_snapshot_v1.json")
    parser.add_argument("--version", default="usgs-2006-2026-v2")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    manifest = freeze_usgs_snapshot(
        args.raw,
        args.rules,
        args.out_normalized,
        args.out_quarantine,
        args.out_manifest,
        snapshot_version=args.version,
        force=args.force,
    )
    a = manifest["audit"]
    print(
        f"Snapshot frozen: {manifest['snapshot_version']} | "
        f"valid={a['normalized_valid']}/{a['source_metadata_count']} | "
        f"quarantined={a['quarantined']} | unique_ids={a['unique_event_ids']} | "
        f"filter_eligible={a['filter_eligible_count']}"
    )


if __name__ == "__main__":
    main()
