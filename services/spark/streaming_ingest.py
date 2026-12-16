"""Magnitara Spark Structured Streaming Job (Service #5).

Reads normalized events from Kafka (`magnitara.events.live` or isolated `magnitara.events.replay`),
deduplicates per micro-batch, classifies spatially via PostGIS `public.classify_point_region`
(same frozen GADM v4.1 polygons as batch), and upserts idempotently into `public` or `replay`.
"""

from __future__ import annotations

import argparse
import json
import os
from typing import Any, Iterable

ALLOWED_NAMESPACES = {
    "live": {
        "topic": "magnitara.events.live",
        "allowed_modes": frozenset({"live"}),
        "upsert_fn": "public.upsert_event_revision",
    },
    "replay": {
        "topic": "magnitara.events.replay",
        "allowed_modes": frozenset({"replay", "synthetic"}),
        "upsert_fn": "replay.upsert_replay_event_revision",
    },
}


def deduplicate_microbatch(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep unique (source, source_event_id, payload_hash) within a micro-batch."""
    seen: set[tuple[str, str, str]] = set()
    unique: list[dict[str, Any]] = []
    for rec in records:
        key = (rec["source"], rec["source_event_id"], rec["payload_hash"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(rec)
    return unique


def write_microbatch_to_postgis(
    records: Iterable[dict[str, Any]],
    *,
    conn: Any,
    namespace: str,
    reference_version: str,
    rules_version: str,
) -> dict[str, int]:
    if namespace not in ALLOWED_NAMESPACES:
        raise ValueError(f"Unknown streaming namespace: {namespace}")
    cfg = ALLOWED_NAMESPACES[namespace]
    allowed_modes = cfg["allowed_modes"]
    upsert_fn = cfg["upsert_fn"]

    deduped = deduplicate_microbatch(records)
    stats = {"received": 0, "upserted": 0, "duplicates_ignored": 0, "rejected_mode": 0}

    sql = f"""
        WITH reg AS (
            SELECT region_group, region_code, region_name, country_iso
            FROM public.classify_point_region(%s, %s)
        )
        SELECT {upsert_fn}(
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s,
            reg.region_group, reg.region_code, reg.region_name, reg.country_iso,
            %s, %s, %s::jsonb
        )
        FROM reg
    """

    with conn.cursor() as cur:
        for r in deduped:
            stats["received"] += 1
            if r.get("mode") not in allowed_modes:
                stats["rejected_mode"] += 1
                continue
            cur.execute(
                sql,
                (
                    r["lat"],
                    r["lon"],
                    r["source"],
                    r["source_event_id"],
                    r["event_time_utc"],
                    r["source_updated_at"],
                    r["ingested_at_utc"],
                    r["lat"],
                    r["lon"],
                    r["depth_km"],
                    r["magnitude"],
                    r["magnitude_type"],
                    r["source_url"],
                    r["mode"],
                    r["payload_hash"],
                    r["mag_band"],
                    r["depth_band"],
                    r["is_depth_extreme"],
                    r["is_active"],
                    r["filter_eligible"],
                    reference_version,
                    rules_version,
                    json.dumps(r.get("source_attributes", {}), ensure_ascii=False),
                ),
            )
            outcome = cur.fetchone()[0]
            if outcome == "inserted_or_updated":
                stats["upserted"] += 1
            else:
                stats["duplicates_ignored"] += 1
    conn.commit()
    return stats


def run_streaming_job(
    *,
    kafka_bootstrap: str,
    dsn: str,
    namespace: str,
    checkpoint_dir: str,
    reference_version: str,
    rules_version: str,
    trigger_seconds: int = 5,
) -> None:
    import psycopg2
    from pyspark.sql import SparkSession

    if namespace not in ALLOWED_NAMESPACES:
        raise ValueError(f"Unsupported namespace: {namespace}")
    topic = ALLOWED_NAMESPACES[namespace]["topic"]

    spark = (
        SparkSession.builder.appName(f"magnitara-streaming-{namespace}")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")

    raw_df = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", kafka_bootstrap)
        .option("subscribe", topic)
        .option("startingOffsets", "latest" if namespace == "live" else "earliest")
        .option("failOnDataLoss", "false")
        .load()
        .selectExpr("CAST(value AS STRING) AS payload")
    )

    def _foreach_batch(batch_df: Any, batch_id: int) -> None:
        rows = [json.loads(r["payload"]) for r in batch_df.collect() if r["payload"]]
        if not rows:
            return
        conn = psycopg2.connect(dsn)
        try:
            stats = write_microbatch_to_postgis(
                rows,
                conn=conn,
                namespace=namespace,
                reference_version=reference_version,
                rules_version=rules_version,
            )
            print(f"[streaming:{namespace}] batch={batch_id} stats={stats}", flush=True)
        finally:
            conn.close()

    query = (
        raw_df.writeStream.foreachBatch(_foreach_batch)
        .option("checkpointLocation", checkpoint_dir)
        .trigger(processingTime=f"{trigger_seconds} seconds")
        .start()
    )
    query.awaitTermination()


def main() -> None:
    parser = argparse.ArgumentParser(description="Magnitara Spark Structured Streaming ingest job")
    parser.add_argument("--kafka", default=os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"))
    parser.add_argument(
        "--dsn",
        default=os.environ.get("DATABASE_URL", "postgresql://magnitara:magnitara@postgis:5432/magnitara"),
    )
    parser.add_argument("--namespace", choices=["live", "replay"], default=os.environ.get("STREAM_NAMESPACE", "live"))
    parser.add_argument(
        "--checkpoint",
        default=os.environ.get("SPARK_CHECKPOINT_DIR", "/opt/magnitara/checkpoints/live"),
    )
    parser.add_argument("--reference-version", default=os.environ.get("REFERENCE_VERSION", "gadm41-nusantara-v1"))
    parser.add_argument("--rules-version", default=os.environ.get("RULES_VERSION", "region-rules-v1"))
    parser.add_argument("--trigger-seconds", type=int, default=int(os.environ.get("TRIGGER_SECONDS", "5")))
    args = parser.parse_args()

    run_streaming_job(
        kafka_bootstrap=args.kafka,
        dsn=args.dsn,
        namespace=args.namespace,
        checkpoint_dir=args.checkpoint,
        reference_version=args.reference_version,
        rules_version=args.rules_version,
        trigger_seconds=args.trigger_seconds,
    )


if __name__ == "__main__":
    main()
