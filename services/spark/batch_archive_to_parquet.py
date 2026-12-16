"""Magnitara Spark Batch Job: Convert curated classified JSONL archive into partitioned Parquet."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import (
    BooleanType,
    DoubleType,
    StringType,
    StructField,
    StructType,
)

CLASSIFIED_EVENT_SCHEMA = StructType(
    [
        StructField("source", StringType(), False),
        StructField("source_event_id", StringType(), False),
        StructField("event_time_utc", StringType(), False),
        StructField("source_updated_at", StringType(), True),
        StructField("ingested_at_utc", StringType(), False),
        StructField("lat", DoubleType(), False),
        StructField("lon", DoubleType(), False),
        StructField("depth_km", DoubleType(), True),
        StructField("magnitude", DoubleType(), True),
        StructField("magnitude_type", StringType(), True),
        StructField("source_url", StringType(), True),
        StructField("mode", StringType(), False),
        StructField("payload_hash", StringType(), False),
        StructField("mag_band", StringType(), False),
        StructField("depth_band", StringType(), False),
        StructField("is_depth_extreme", BooleanType(), False),
        StructField("is_active", BooleanType(), False),
        StructField("filter_eligible", BooleanType(), False),
        StructField("region_group", StringType(), False),
        StructField("region_code", StringType(), False),
        StructField("region_name", StringType(), True),
        StructField("country_iso", StringType(), True),
        StructField("reference_version", StringType(), False),
        StructField("rules_version", StringType(), False),
    ]
)


def run_batch_to_parquet(input_jsonl: Path, output_parquet: Path, master: str | None = None) -> dict[str, int]:
    builder = SparkSession.builder.appName("magnitara-batch-archive-to-parquet")
    if master:
        builder = builder.master(master)
    spark = builder.getOrCreate()
    try:
        df = (
            spark.read.schema(CLASSIFIED_EVENT_SCHEMA)
            .json(str(input_jsonl))
            .withColumn("event_year", F.substring(F.col("event_time_utc"), 1, 4).cast("int"))
        )
        input_count = df.count()

        (
            df.repartition("event_year")
            .write.mode("overwrite")
            .partitionBy("event_year")
            .parquet(str(output_parquet))
        )

        verified_count = spark.read.parquet(str(output_parquet)).count()
        if verified_count != input_count:
            raise RuntimeError(f"Parquet conservation mismatch: input={input_count}, parquet={verified_count}")

        return {"input_rows": input_count, "parquet_rows": verified_count}
    finally:
        spark.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Magnitara Spark batch JSONL -> Parquet job")
    parser.add_argument("--input", type=Path, default=Path("/opt/magnitara/data/curated/events_classified_v1.jsonl"))
    parser.add_argument("--output", type=Path, default=Path("/opt/magnitara/data/parquet/events_classified"))
    parser.add_argument("--master", default=None)
    args = parser.parse_args()

    res = run_batch_to_parquet(args.input, args.output, master=args.master)
    print(json.dumps(res, indent=2), flush=True)


if __name__ == "__main__":
    main()
