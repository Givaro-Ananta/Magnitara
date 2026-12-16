"""Kontrak data ingest dan aturan klasifikasi deskriptif Magnitara."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CONTRACT_FIELDS = (
    "source",
    "source_event_id",
    "event_time_utc",
    "source_updated_at",
    "ingested_at_utc",
    "lat",
    "lon",
    "depth_km",
    "magnitude",
    "magnitude_type",
    "source_url",
    "mode",
)

VALID_MODES = frozenset({"batch", "live", "replay", "synthetic"})


def load_rules(config_path: str | Path) -> dict[str, Any]:
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def epoch_ms_to_iso_utc(epoch_ms: Any) -> str | None:
    if epoch_ms is None:
        return None
    if isinstance(epoch_ms, bool) or not isinstance(epoch_ms, (int, float)):
        raise ValueError(f"Invalid epoch_ms type: {type(epoch_ms).__name__}")
    if not math.isfinite(epoch_ms):
        raise ValueError("Non-finite epoch_ms")
    dt = datetime.fromtimestamp(epoch_ms / 1000.0, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _clean_float(val: Any, field_name: str, *, allow_null: bool = True) -> float | None:
    if val is None:
        if allow_null:
            return None
        raise ValueError(f"{field_name} is required")
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{field_name} must be numeric, got {type(val).__name__}")
    fval = float(val)
    if not math.isfinite(fval):
        raise ValueError(f"{field_name} is not finite")
    return fval


def classify_magnitude_band(magnitude: float | None) -> str:
    if magnitude is None:
        return "tidak_diketahui"
    if magnitude < 4.5:
        return "<4.5"
    if magnitude < 5.0:
        return "4.5-<5.0"
    if magnitude < 6.0:
        return "5.0-<6.0"
    if magnitude < 7.0:
        return "6.0-<7.0"
    return ">=7.0"


def classify_depth(
    depth_km: float | None,
    *,
    min_normal_km: float = 0.0,
    max_normal_km: float = 700.0,
) -> tuple[str, bool]:
    """Return (depth_band, is_depth_extreme). Keeps raw depth unmodified."""
    if depth_km is None:
        return ("tidak_diketahui", False)
    is_extreme = depth_km < min_normal_km or depth_km > max_normal_km
    if depth_km < 70.0:
        band = "dangkal"
    elif depth_km < 300.0:
        band = "menengah"
    else:
        band = "dalam"
    return (band, is_extreme)


def is_in_bbox(lat: float, lon: float, bbox: dict[str, float]) -> bool:
    return (
        bbox["min_lat"] <= lat <= bbox["max_lat"]
        and bbox["min_lon"] <= lon <= bbox["max_lon"]
    )


def canonical_payload_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def normalize_usgs_feature(
    feature: dict[str, Any],
    *,
    source: str,
    mode: str,
    ingested_at_utc: str,
    rules: dict[str, Any],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Normalize a single USGS GeoJSON feature.

    Returns (normalized_record, None) if valid, or (None, quarantine_record) if corrupt.
    Null values in optional fields are preserved as None (never coerced to 0).
    """
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported mode: {mode}")

    errors: list[str] = []
    if not isinstance(feature, dict):
        return None, {"reason": ["feature is not a dict"], "raw": feature}

    event_id = feature.get("id")
    if not isinstance(event_id, str) or not event_id.strip():
        errors.append("missing or invalid source_event_id")

    props = feature.get("properties")
    if not isinstance(props, dict):
        errors.append("missing or invalid properties")
        props = {}

    geom = feature.get("geometry")
    coords = geom.get("coordinates") if isinstance(geom, dict) else None
    if not isinstance(geom, dict) or geom.get("type") != "Point" or not isinstance(coords, list) or len(coords) < 2:
        errors.append("missing or invalid Point geometry")
        lon = lat = depth_km = None
    else:
        try:
            lon = _clean_float(coords[0], "lon", allow_null=False)
            lat = _clean_float(coords[1], "lat", allow_null=False)
            depth_km = _clean_float(coords[2], "depth_km", allow_null=True) if len(coords) >= 3 else None
            if lat is not None and not (-90.0 <= lat <= 90.0):
                errors.append(f"lat out of range: {lat}")
            if lon is not None and not (-180.0 <= lon <= 180.0):
                errors.append(f"lon out of range: {lon}")
        except ValueError as exc:
            errors.append(str(exc))
            lon = lat = depth_km = None

    try:
        event_time_utc = epoch_ms_to_iso_utc(props.get("time"))
        if event_time_utc is None:
            errors.append("missing event_time_utc (properties.time)")
    except ValueError as exc:
        errors.append(f"event_time_utc: {exc}")
        event_time_utc = None

    try:
        source_updated_at = epoch_ms_to_iso_utc(props.get("updated"))
    except ValueError as exc:
        errors.append(f"source_updated_at: {exc}")
        source_updated_at = None

    try:
        magnitude = _clean_float(props.get("mag"), "magnitude", allow_null=True)
    except ValueError as exc:
        errors.append(str(exc))
        magnitude = None

    mag_type = props.get("magType")
    if mag_type is not None and not isinstance(mag_type, str):
        errors.append("magnitude_type must be string or null")

    source_url = props.get("url")
    if source_url is not None and not isinstance(source_url, str):
        errors.append("source_url must be string or null")

    if errors:
        return None, {
            "source": source,
            "mode": mode,
            "ingested_at_utc": ingested_at_utc,
            "source_event_id": event_id if isinstance(event_id, str) else None,
            "reasons": errors,
            "raw_feature": feature,
        }

    thresholds = rules["depth_extreme_thresholds"]
    depth_band, is_depth_extreme = classify_depth(
        depth_km,
        min_normal_km=thresholds["min_normal_km"],
        max_normal_km=thresholds["max_normal_km"],
    )
    mag_band = classify_magnitude_band(magnitude)

    event_type = props.get("type")
    status = props.get("status")
    is_active = status != "deleted"
    in_box = is_in_bbox(lat, lon, rules["bbox"])  # type: ignore[arg-type]
    min_mag = rules["catalog_filter"]["min_magnitude"]
    target_type = rules["catalog_filter"]["event_type"]
    filter_eligible = (
        is_active
        and event_type == target_type
        and magnitude is not None
        and magnitude >= min_mag
        and in_box
    )

    core = {
        "source": source,
        "source_event_id": event_id.strip(),
        "event_time_utc": event_time_utc,
        "source_updated_at": source_updated_at,
        "ingested_at_utc": ingested_at_utc,
        "lat": lat,
        "lon": lon,
        "depth_km": depth_km,
        "magnitude": magnitude,
        "magnitude_type": mag_type,
        "source_url": source_url,
        "mode": mode,
    }

    source_attributes = {
        "place": props.get("place"),
        "status": status,
        "event_type": event_type,
        "tsunami": props.get("tsunami"),
        "alert": props.get("alert"),
        "mmi": props.get("mmi"),
        "felt": props.get("felt"),
        "cdi": props.get("cdi"),
        "tz": props.get("tz"),
    }

    # Payload hash excludes ingested_at_utc and mode so identical source revisions deduplicate cleanly.
    revision_signature = {k: v for k, v in core.items() if k not in ("ingested_at_utc", "mode")}
    revision_signature["source_attributes"] = source_attributes

    record = {
        **core,
        "payload_hash": canonical_payload_hash(revision_signature),
        "mag_band": mag_band,
        "depth_band": depth_band,
        "is_depth_extreme": is_depth_extreme,
        "is_active": is_active,
        "filter_eligible": filter_eligible,
        "source_attributes": source_attributes,
    }
    return record, None
