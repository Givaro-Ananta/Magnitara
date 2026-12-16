"""Partitioned USGS FDSN downloader with bounded retry, count verification, and overwrite guard."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.common.contract import load_rules

FDSN_BASE = "https://earthquake.usgs.gov/fdsnws/event/1"


def build_fdsn_url(
    endpoint: str,
    *,
    starttime: str,
    endtime: str,
    rules: dict[str, Any],
    fmt: str | None = None,
) -> str:
    bbox = rules["bbox"]
    flt = rules["catalog_filter"]
    params: dict[str, Any] = {
        "starttime": starttime,
        "endtime": endtime,
        "minlatitude": bbox["min_lat"],
        "maxlatitude": bbox["max_lat"],
        "minlongitude": bbox["min_lon"],
        "maxlongitude": bbox["max_lon"],
        "minmagnitude": flt["min_magnitude"],
        "eventtype": flt["event_type"],
    }
    if fmt is not None:
        params["format"] = fmt
        params["orderby"] = "time-asc"
    return f"{FDSN_BASE}/{endpoint}?{urllib.parse.urlencode(params)}"


def http_get_with_retry(
    url: str,
    *,
    max_attempts: int = 3,
    base_delay_sec: float = 1.0,
    timeout_sec: float = 30.0,
    opener: Callable[[str, float], bytes] | None = None,
    sleeper: Callable[[float], None] = time.sleep,
) -> bytes:
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            if opener is not None:
                return opener(url, timeout_sec)
            req = urllib.request.Request(url, headers={"User-Agent": "Magnitara-Batch/1.0"})
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"Unexpected HTTP {resp.status}")
                return resp.read()
        except Exception as exc:
            last_exc = exc
            if attempt < max_attempts:
                sleeper(base_delay_sec * (2 ** (attempt - 1)))
    assert last_exc is not None
    raise last_exc


def fetch_partition(
    starttime: str,
    endtime: str,
    out_geojson: Path,
    rules_path: Path,
    *,
    force: bool = False,
    opener: Callable[[str, float], bytes] | None = None,
    sleeper: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    if out_geojson.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite frozen partition {out_geojson} without --force")

    rules = load_rules(rules_path)
    count_url = build_fdsn_url("count", starttime=starttime, endtime=endtime, rules=rules)
    query_url = build_fdsn_url("query", starttime=starttime, endtime=endtime, rules=rules, fmt="geojson")

    expected_count = int(http_get_with_retry(count_url, opener=opener, sleeper=sleeper).decode("utf-8").strip())
    if expected_count > 20000:
        raise ValueError(f"Partition count {expected_count} exceeds USGS 20,000 limit; split window smaller.")

    raw_bytes = http_get_with_retry(query_url, opener=opener, sleeper=sleeper)
    payload = json.loads(raw_bytes.decode("utf-8"))
    actual_count = len(payload.get("features", []))
    meta_count = payload.get("metadata", {}).get("count")

    if actual_count != expected_count or meta_count != expected_count:
        raise ValueError(
            f"Count mismatch for [{starttime}, {endtime}]: count_endpoint={expected_count}, "
            f"metadata={meta_count}, features={actual_count}"
        )

    out_geojson.parent.mkdir(parents=True, exist_ok=True)
    out_geojson.write_bytes(raw_bytes)
    return {
        "path": str(out_geojson),
        "starttime": starttime,
        "endtime": endtime,
        "count": actual_count,
        "bytes": len(raw_bytes),
        "sha256": hashlib.sha256(raw_bytes).hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch a single verified USGS FDSN GeoJSON time partition")
    parser.add_argument("--starttime", required=True, help="ISO UTC inclusive start, e.g. 2026-01-01T00:00:00")
    parser.add_argument("--endtime", required=True, help="ISO UTC inclusive end, e.g. 2026-12-15T16:17:11.230")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rules", type=Path, default=ROOT / "config/region_mapping_v1.json")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    res = fetch_partition(args.starttime, args.endtime, args.out, args.rules, force=args.force)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
