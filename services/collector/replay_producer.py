"""Isolated Replay & Synthetic Stress Producer for Magnitara.

Emits archived records to `magnitara.events.replay` at a controlled rate (default 10 events/s,
1,000 events) to benchmark p95 ingest-to-API latency and test out-of-order revisions without
ever writing to production topics (`magnitara.events.live`).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.common.contract import canonical_payload_hash, classify_magnitude_band

FORBIDDEN_PRODUCTION_TOPICS = frozenset({"magnitara.events.live"})


def prepare_replay_record(record: dict[str, Any], *, mode: str = "replay", emit_ts_utc: str) -> dict[str, Any]:
    if mode not in ("replay", "synthetic"):
        raise ValueError(f"Replay producer only allows replay/synthetic modes, got: {mode}")
    return {
        **record,
        "mode": mode,
        "ingested_at_utc": emit_ts_utc,
    }


def make_revision_variants(record: dict[str, Any], *, emit_ts_utc: str) -> list[dict[str, Any]]:
    """Build deterministic revision test sequence:
    1) initial event, 2) identical duplicate, 3) newer revision (+0.2 mag, +10m updated),
    4) out-of-order older revision (-0.1 mag, -10m updated; must NOT overwrite #3).
    """
    base_upd = datetime.fromisoformat(record["source_updated_at"].replace("Z", "+00:00"))
    newer_upd = (base_upd + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    older_upd = (base_upd - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    def _variant(mag: float, upd_iso: str) -> dict[str, Any]:
        v = prepare_replay_record(record, mode="synthetic", emit_ts_utc=emit_ts_utc)
        v["magnitude"] = round(mag, 2)
        v["mag_band"] = classify_magnitude_band(v["magnitude"])
        v["source_updated_at"] = upd_iso
        sig = {k: v[k] for k in (
            "source", "source_event_id", "event_time_utc", "source_updated_at",
            "lat", "lon", "depth_km", "magnitude", "magnitude_type", "source_url",
        )}
        sig["source_attributes"] = v["source_attributes"]
        v["payload_hash"] = canonical_payload_hash(sig)
        return v

    initial = prepare_replay_record(record, mode="synthetic", emit_ts_utc=emit_ts_utc)
    duplicate = dict(initial)
    newer = _variant(record["magnitude"] + 0.2, newer_upd)
    late_older = _variant(max(4.5, record["magnitude"] - 0.1), older_upd)
    return [initial, duplicate, newer, late_older]


def run_replay(
    archive_jsonl: Path,
    *,
    topic: str,
    bootstrap_servers: str,
    rate_eps: float,
    limit: int,
    mode: str = "replay",
    with_revisions: bool = False,
) -> dict[str, Any]:
    if topic in FORBIDDEN_PRODUCTION_TOPICS:
        raise ValueError(f"Refusing to emit replay data to production topic: {topic}")

    from kafka import KafkaProducer

    producer = KafkaProducer(
        bootstrap_servers=bootstrap_servers.split(","),
        key_serializer=lambda k: k.encode("utf-8"),
        value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode("utf-8"),
        acks="all",
    )

    interval = 1.0 / rate_eps if rate_eps > 0 else 0.0
    sent = 0
    started = time.monotonic()

    with open(archive_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            if sent >= limit:
                break
            line = line.strip()
            if not line:
                continue
            raw_rec = json.loads(line)
            now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

            batch = (
                make_revision_variants(raw_rec, emit_ts_utc=now_utc)
                if with_revisions and sent < 5
                else [prepare_replay_record(raw_rec, mode=mode, emit_ts_utc=now_utc)]
            )
            for item in batch:
                producer.send(topic, key=item["source_event_id"], value=item)
                sent += 1
                if interval > 0:
                    target = started + sent * interval
                    sleep_for = target - time.monotonic()
                    if sleep_for > 0:
                        time.sleep(sleep_for)
                if sent >= limit:
                    break

    producer.flush(timeout=30)
    elapsed = time.monotonic() - started
    return {
        "topic": topic,
        "mode": mode,
        "sent": sent,
        "elapsed_seconds": round(elapsed, 3),
        "actual_rate_eps": round(sent / elapsed, 2) if elapsed > 0 else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Magnitara Isolated Replay Producer")
    parser.add_argument("--input", type=Path, default=ROOT / "data/curated/usgs_2016_2026_normalized.jsonl")
    parser.add_argument("--kafka", default=os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"))
    parser.add_argument("--topic", default=os.environ.get("KAFKA_REPLAY_TOPIC", "magnitara.events.replay"))
    parser.add_argument("--rate", type=float, default=10.0, help="Events per second (default 10)")
    parser.add_argument("--count", type=int, default=1000, help="Total events to emit (default 1000)")
    parser.add_argument("--mode", choices=["replay", "synthetic"], default="replay")
    parser.add_argument("--with-revisions", action="store_true")
    args = parser.parse_args()

    res = run_replay(
        args.input,
        topic=args.topic,
        bootstrap_servers=args.kafka,
        rate_eps=args.rate,
        limit=args.count,
        mode=args.mode,
        with_revisions=args.with_revisions,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
