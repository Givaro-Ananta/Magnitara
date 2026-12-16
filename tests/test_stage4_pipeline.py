"""Offline unit tests for Stage 4/5 pipeline modules (Collector, Replay, Streaming, Fetcher, Compose)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.batch.fetch_usgs_partition import fetch_partition
from pipeline.common.contract import load_rules
from services.collector.collector import CollectorMetrics, FeedCollector
from services.collector.replay_producer import (
    make_revision_variants,
    prepare_replay_record,
    run_replay,
)
from services.spark.streaming_ingest import deduplicate_microbatch, write_microbatch_to_postgis

RULES_PATH = ROOT / "config/region_mapping_v1.json"


class _FakePublisher:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str, dict[str, Any]]] = []
        self.flushed = 0

    def publish(self, topic: str, key: str, value: dict[str, Any]) -> None:
        self.messages.append((topic, key, value))

    def flush(self) -> None:
        self.flushed += 1


class _FakeStateStore:
    def __init__(self) -> None:
        self.successes: list[tuple[str, int, int]] = []
        self.failures: list[tuple[str, int, str]] = []

    def record_success(self, feed_name: str, poll_interval: int, event_count: int, now_utc: str) -> None:
        self.successes.append((feed_name, poll_interval, event_count))

    def record_failure(self, feed_name: str, poll_interval: int, error: str, now_utc: str) -> None:
        self.failures.append((feed_name, poll_interval, error))


class _FakeCursor:
    def __init__(self, calls: list[tuple[str, tuple[Any, ...]]]) -> None:
        self._calls = calls

    def execute(self, sql: str, params: tuple[Any, ...]) -> None:
        self._calls.append((sql, params))

    def fetchone(self) -> tuple[str]:
        return ("inserted_or_updated",)

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class _FakeConn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.committed = 0

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.calls)

    def commit(self) -> None:
        self.committed += 1


def _feature(event_id: str, lon: float, lat: float, mag: float = 5.0, updated: int = 1797420000000, etype: str = "earthquake") -> dict[str, Any]:
    return {
        "type": "Feature",
        "id": event_id,
        "properties": {
            "mag": mag,
            "place": "Test",
            "time": 1797419000000,
            "updated": updated,
            "url": f"https://earthquake.usgs.gov/earthquakes/eventpage/{event_id}",
            "status": "reviewed",
            "magType": "mb",
            "type": etype,
        },
        "geometry": {"type": "Point", "coordinates": [lon, lat, 25.0]},
    }


class TestCollector(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_rules(RULES_PATH)

    def test_bbox_filtering_quarantine_and_revision_reemission(self) -> None:
        pub = _FakePublisher()
        store = _FakeStateStore()
        metrics = CollectorMetrics()

        payloads = [
            {
                "features": [
                    _feature("in_idn", 107.6, -6.9, mag=5.0, updated=1797420000000),
                    _feature("outside_japan", 139.7, 35.6, mag=5.5),
                    _feature("quarry_blast", 107.6, -6.9, mag=4.6, etype="quarry blast"),
                    {"type": "Feature", "id": "corrupt_1", "properties": {"time": None}, "geometry": None},
                ]
            },
            # Second poll: unchanged in_idn should be skipped; revised updated timestamp should re-emit
            {
                "features": [
                    _feature("in_idn", 107.6, -6.9, mag=5.0, updated=1797420000000),
                ]
            },
            {
                "features": [
                    _feature("in_idn", 107.6, -6.9, mag=5.2, updated=1797420600000),
                ]
            },
        ]
        idx = {"i": 0}

        def fake_fetch(_url: str) -> dict[str, Any]:
            res = payloads[idx["i"]]
            idx["i"] += 1
            return res

        collector = FeedCollector(
            feed_url="http://mock",
            feed_name="usgs_4.5_day",
            live_topic="magnitara.events.live",
            quarantine_topic="magnitara.events.quarantine",
            poll_interval=60,
            rules=self.rules,
            publisher=pub,
            state_store=store,
            metrics=metrics,
            fetcher=fake_fetch,
        )

        s1 = collector.poll_once()
        self.assertEqual(s1["in_bbox"], 1)
        self.assertEqual(s1["emitted"], 1)
        self.assertEqual(s1["quarantined"], 1)

        s2 = collector.poll_once()
        self.assertEqual(s2["emitted"], 0)
        self.assertEqual(s2["unchanged"], 1)

        s3 = collector.poll_once()
        self.assertEqual(s3["emitted"], 1)
        self.assertEqual(len(store.successes), 3)

        live_msgs = [m for m in pub.messages if m[0] == "magnitara.events.live"]
        quar_msgs = [m for m in pub.messages if m[0] == "magnitara.events.quarantine"]
        self.assertEqual(len(live_msgs), 2)
        self.assertEqual(len(quar_msgs), 1)
        self.assertEqual(live_msgs[1][2]["magnitude"], 5.2)

    def test_consecutive_failures_trigger_stale_metric(self) -> None:
        pub = _FakePublisher()
        store = _FakeStateStore()
        metrics = CollectorMetrics()

        def failing_fetch(_url: str) -> dict[str, Any]:
            raise OSError("DNS lookup failed")

        collector = FeedCollector(
            feed_url="http://mock",
            feed_name="usgs_4.5_day",
            live_topic="magnitara.events.live",
            quarantine_topic="magnitara.events.quarantine",
            poll_interval=60,
            rules=self.rules,
            publisher=pub,
            state_store=store,
            metrics=metrics,
            fetcher=failing_fetch,
        )

        for _ in range(3):
            with self.assertRaises(OSError):
                collector.poll_once()

        self.assertEqual(len(store.failures), 3)
        prom_text = metrics.render_prometheus()
        self.assertIn("magnitara_collector_consecutive_failures 3", prom_text)
        self.assertIn('magnitara_collector_polls_total{status="failure"} 3', prom_text)


class TestReplayAndStreamingIsolation(unittest.TestCase):
    def test_replay_producer_blocks_production_topic(self) -> None:
        with self.assertRaises(ValueError):
            run_replay(
                ROOT / "data/curated/usgs_2016_2026_normalized.jsonl",
                topic="magnitara.events.live",
                bootstrap_servers="localhost:9092",
                rate_eps=10.0,
                limit=5,
            )

    def test_revision_variants_sequence(self) -> None:
        base = {
            "source": "usgs_fdsn",
            "source_event_id": "us_rev_1",
            "event_time_utc": "2024-11-01T08:00:00.000Z",
            "source_updated_at": "2024-11-01T09:00:00.000Z",
            "ingested_at_utc": "2026-12-16T00:00:00.000Z",
            "lat": -6.9,
            "lon": 107.6,
            "depth_km": 20.0,
            "magnitude": 5.0,
            "magnitude_type": "mb",
            "source_url": "https://earthquake.usgs.gov/earthquakes/eventpage/us_rev_1",
            "mode": "batch",
            "payload_hash": "base_hash",
            "mag_band": "5.0-<6.0",
            "depth_band": "dangkal",
            "is_depth_extreme": False,
            "is_active": True,
            "filter_eligible": True,
            "source_attributes": {"place": "Test", "status": "reviewed"},
        }
        variants = make_revision_variants(base, emit_ts_utc="2026-12-16T12:00:00.000Z")
        self.assertEqual(len(variants), 4)
        self.assertEqual(variants[0]["payload_hash"], variants[1]["payload_hash"])
        self.assertGreater(variants[2]["source_updated_at"], variants[0]["source_updated_at"])
        self.assertLess(variants[3]["source_updated_at"], variants[0]["source_updated_at"])
        self.assertTrue(all(v["mode"] == "synthetic" for v in variants))

    def test_streaming_microbatch_dedup_and_namespace_isolation(self) -> None:
        base = {
            "source": "usgs_feed",
            "source_event_id": "us_stream_1",
            "event_time_utc": "2026-12-15T10:00:00.000Z",
            "source_updated_at": "2026-12-15T10:05:00.000Z",
            "ingested_at_utc": "2026-12-16T12:00:00.000Z",
            "lat": -6.9,
            "lon": 107.6,
            "depth_km": 15.0,
            "magnitude": 4.8,
            "magnitude_type": "mb",
            "source_url": "https://example.org",
            "mode": "live",
            "payload_hash": "hash_a",
            "mag_band": "4.5-<5.0",
            "depth_band": "dangkal",
            "is_depth_extreme": False,
            "is_active": True,
            "filter_eligible": True,
            "source_attributes": {},
        }
        replay_row = prepare_replay_record(base, mode="replay", emit_ts_utc="2026-12-16T12:00:01.000Z")
        replay_row["source_event_id"] = "us_replay_leak"
        replay_row["payload_hash"] = "hash_replay"

        deduped = deduplicate_microbatch([base, dict(base), replay_row])
        self.assertEqual(len(deduped), 2)

        # Live namespace rejects replay_row and writes ONLY via public.upsert_event_revision
        live_conn = _FakeConn()
        live_stats = write_microbatch_to_postgis(
            [base, dict(base), replay_row],
            conn=live_conn,
            namespace="live",
            reference_version="gadm41-nusantara-v1",
            rules_version="region-rules-v1",
        )
        self.assertEqual(live_stats["upserted"], 1)
        self.assertEqual(live_stats["rejected_mode"], 1)
        self.assertEqual(len(live_conn.calls), 1)
        self.assertIn("public.upsert_event_revision", live_conn.calls[0][0])

        # Replay namespace rejects live row and writes ONLY via replay.upsert_replay_event_revision
        replay_conn = _FakeConn()
        replay_stats = write_microbatch_to_postgis(
            [base, replay_row],
            conn=replay_conn,
            namespace="replay",
            reference_version="gadm41-nusantara-v1",
            rules_version="region-rules-v1",
        )
        self.assertEqual(replay_stats["upserted"], 1)
        self.assertEqual(replay_stats["rejected_mode"], 1)
        self.assertEqual(len(replay_conn.calls), 1)
        self.assertIn("replay.upsert_replay_event_revision", replay_conn.calls[0][0])


class TestPartitionedFetcherAndCompose(unittest.TestCase):
    def test_fetcher_retry_count_validation_and_overwrite_guard(self) -> None:
        attempts = {"n": 0}
        sleeps: list[float] = []

        def flaky_opener(url: str, _timeout: float) -> bytes:
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise OSError("temporary DNS failure")
            if "/count?" in url:
                return b"1"
            return json.dumps({"metadata": {"count": 1}, "features": [_feature("e1", 107.6, -6.9)]}).encode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "part.geojson"
            res = fetch_partition(
                "2024-11-01T00:00:00",
                "2024-11-30T23:59:59.999",
                out,
                RULES_PATH,
                opener=flaky_opener,
                sleeper=sleeps.append,
            )
            self.assertEqual(res["count"], 1)
            self.assertEqual(sleeps, [1.0])
            self.assertTrue(out.exists())

            # Overwrite guard
            with self.assertRaises(FileExistsError):
                fetch_partition("2024-11-01T00:00:00", "2024-11-30T23:59:59.999", out, RULES_PATH, opener=flaky_opener)

            # Count > 20,000 guard
            with self.assertRaises(ValueError):
                fetch_partition(
                    "2016-01-01T00:00:00",
                    "2026-12-15T16:17:11.230",
                    Path(tmp) / "too_big.geojson",
                    RULES_PATH,
                    opener=lambda _u, _t: b"25000",
                )

    def test_docker_compose_has_11_services_within_6gib_ram_budget(self) -> None:
        proc = subprocess.run(
            ["docker", "compose", "--profile", "full", "config", "--format", "json"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        cfg = json.loads(proc.stdout)
        services = cfg["services"]
        self.assertEqual(len(services), 11, f"Expected 11 services, found {sorted(services.keys())}")

        total_bytes = 0
        for name, spec in services.items():
            mem_limit = spec.get("mem_limit")
            self.assertIsNotNone(mem_limit, f"Service {name} missing mem_limit")
            total_bytes += int(mem_limit)

        six_gib = 6 * 1024 * 1024 * 1024
        self.assertLessEqual(
            total_bytes,
            six_gib,
            f"Total mem_limit {total_bytes / (1024**3):.3f} GiB exceeds 6.0 GiB budget",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
