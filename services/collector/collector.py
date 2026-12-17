"""Magnitara USGS GeoJSON Feed Collector (Service #1).

Polls USGS `4.5_day` feed periodically, filters identically to the batch contract,
emits normalized records to Kafka (`magnitara.events.live`), quarantines corrupt
features (`magnitara.events.quarantine`), updates `public.feed_poll_state`, and
exposes Prometheus metrics on :9101/metrics.
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import signal
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.common.contract import is_in_bbox, load_rules, normalize_usgs_feature

DEFAULT_FEED_URL = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_day.geojson"


class MessagePublisher(Protocol):
    def publish(self, topic: str, key: str, value: dict[str, Any]) -> None: ...
    def flush(self) -> None: ...


class PollStateStore(Protocol):
    def record_success(self, feed_name: str, poll_interval: int, event_count: int, now_utc: str) -> None: ...
    def record_failure(self, feed_name: str, poll_interval: int, error: str, now_utc: str) -> None: ...


class CollectorMetrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.polls_success = 0
        self.polls_failure = 0
        self.consecutive_failures = 0
        self.last_success_epoch = 0.0
        self.events_emitted = 0
        self.events_skipped_unchanged = 0
        self.events_quarantined = 0
        self.last_poll_duration_seconds = 0.0

    def render_prometheus(self) -> str:
        with self._lock:
            age = max(0.0, time.time() - self.last_success_epoch) if self.last_success_epoch > 0 else -1.0
            lines = [
                "# HELP magnitara_collector_polls_total Total USGS feed poll attempts by status.",
                "# TYPE magnitara_collector_polls_total counter",
                f'magnitara_collector_polls_total{{status="success"}} {self.polls_success}',
                f'magnitara_collector_polls_total{{status="failure"}} {self.polls_failure}',
                "# HELP magnitara_collector_consecutive_failures Consecutive failed polls.",
                "# TYPE magnitara_collector_consecutive_failures gauge",
                f"magnitara_collector_consecutive_failures {self.consecutive_failures}",
                "# HELP magnitara_collector_last_success_timestamp_seconds Unix timestamp of last successful poll.",
                "# TYPE magnitara_collector_last_success_timestamp_seconds gauge",
                f"magnitara_collector_last_success_timestamp_seconds {self.last_success_epoch:.3f}",
                "# HELP magnitara_collector_feed_age_seconds Seconds since last successful poll (-1 if never).",
                "# TYPE magnitara_collector_feed_age_seconds gauge",
                f"magnitara_collector_feed_age_seconds {age:.3f}",
                "# HELP magnitara_collector_events_emitted_total Total valid events emitted to Kafka.",
                "# TYPE magnitara_collector_events_emitted_total counter",
                f"magnitara_collector_events_emitted_total {self.events_emitted}",
                "# HELP magnitara_collector_events_quarantined_total Total corrupt events quarantined.",
                "# TYPE magnitara_collector_events_quarantined_total counter",
                f"magnitara_collector_events_quarantined_total {self.events_quarantined}",
                "# HELP magnitara_collector_poll_duration_seconds Duration of last poll cycle.",
                "# TYPE magnitara_collector_poll_duration_seconds gauge",
                f"magnitara_collector_poll_duration_seconds {self.last_poll_duration_seconds:.4f}",
            ]
            return "\n".join(lines) + "\n"


def start_metrics_server(metrics: CollectorMetrics, port: int) -> http.server.ThreadingHTTPServer:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/metrics":
                body = metrics.render_prometheus().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/health":
                body = b'{"status":"ok","service":"collector"}\n'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


class KafkaMessagePublisher:
    def __init__(self, bootstrap_servers: str, ensure_topics: tuple[str, ...] = ()) -> None:
        from kafka import KafkaProducer  # lazy import so unit tests run without kafka-python

        servers = bootstrap_servers.split(",")
        if ensure_topics:
            try:
                from kafka.admin import KafkaAdminClient, NewTopic
                from kafka.errors import TopicAlreadyExistsError

                admin = KafkaAdminClient(bootstrap_servers=servers, client_id="magnitara-topic-init")
                try:
                    existing = set(admin.list_topics())
                    missing = [
                        NewTopic(name=t, num_partitions=2, replication_factor=1)
                        for t in ensure_topics
                        if t not in existing
                    ]
                    if missing:
                        admin.create_topics(new_topics=missing, validate_only=False)
                except TopicAlreadyExistsError:
                    pass
                finally:
                    admin.close()
            except Exception as exc:
                print(f"[collector] topic init notice: {exc}", file=sys.stderr, flush=True)

        self._producer = KafkaProducer(
            bootstrap_servers=servers,
            key_serializer=lambda k: k.encode("utf-8"),
            value_serializer=lambda v: json.dumps(v, ensure_ascii=False).encode("utf-8"),
            acks="all",
            retries=3,
        )

    def publish(self, topic: str, key: str, value: dict[str, Any]) -> None:
        self._producer.send(topic, key=key, value=value)

    def flush(self) -> None:
        self._producer.flush(timeout=15)


class PostgresPollStateStore:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def _exec(self, sql: str, params: tuple[Any, ...]) -> None:
        import psycopg2

        conn = psycopg2.connect(self._dsn)
        try:
            with conn.cursor() as cur:
                cur.execute(sql, params)
            conn.commit()
        finally:
            conn.close()

    def record_success(self, feed_name: str, poll_interval: int, event_count: int, now_utc: str) -> None:
        self._exec(
            """
            INSERT INTO public.feed_poll_state (
                feed_name, active_mode, poll_interval_seconds,
                last_attempt_at_utc, last_success_at_utc, consecutive_failures,
                last_event_count, last_error, updated_at_utc
            ) VALUES (%s, 'live', %s, %s, %s, 0, %s, NULL, %s)
            ON CONFLICT (feed_name) DO UPDATE SET
                poll_interval_seconds = EXCLUDED.poll_interval_seconds,
                last_attempt_at_utc   = EXCLUDED.last_attempt_at_utc,
                last_success_at_utc   = EXCLUDED.last_success_at_utc,
                consecutive_failures  = 0,
                last_event_count      = EXCLUDED.last_event_count,
                last_error            = NULL,
                updated_at_utc        = EXCLUDED.updated_at_utc
            """,
            (feed_name, poll_interval, now_utc, now_utc, event_count, now_utc),
        )

    def record_failure(self, feed_name: str, poll_interval: int, error: str, now_utc: str) -> None:
        self._exec(
            """
            INSERT INTO public.feed_poll_state (
                feed_name, active_mode, poll_interval_seconds,
                last_attempt_at_utc, last_success_at_utc, consecutive_failures,
                last_error, updated_at_utc
            ) VALUES (%s, 'live', %s, %s, NULL, 1, %s, %s)
            ON CONFLICT (feed_name) DO UPDATE SET
                poll_interval_seconds = EXCLUDED.poll_interval_seconds,
                last_attempt_at_utc   = EXCLUDED.last_attempt_at_utc,
                consecutive_failures  = public.feed_poll_state.consecutive_failures + 1,
                last_error            = EXCLUDED.last_error,
                updated_at_utc        = EXCLUDED.updated_at_utc
            """,
            (feed_name, poll_interval, now_utc, error[:500], now_utc),
        )


def default_fetch_json(url: str, timeout_sec: float = 20.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "Magnitara-Collector/1.0"})
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        if resp.status != 200:
            raise RuntimeError(f"USGS feed returned HTTP {resp.status}")
        return json.loads(resp.read().decode("utf-8"))


class FeedCollector:
    def __init__(
        self,
        *,
        feed_url: str,
        feed_name: str,
        live_topic: str,
        quarantine_topic: str,
        poll_interval: int,
        rules: dict[str, Any],
        publisher: MessagePublisher,
        state_store: PollStateStore | None,
        metrics: CollectorMetrics,
        fetcher: Callable[[str], dict[str, Any]] = default_fetch_json,
    ) -> None:
        self.feed_url = feed_url
        self.feed_name = feed_name
        self.live_topic = live_topic
        self.quarantine_topic = quarantine_topic
        self.poll_interval = poll_interval
        self.rules = rules
        self.publisher = publisher
        self.state_store = state_store
        self.metrics = metrics
        self.fetcher = fetcher
        self._seen_signatures: dict[str, str] = {}  # source_event_id -> last payload_hash

    def poll_once(self) -> dict[str, int]:
        t0 = time.monotonic()
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        stats = {"total_in_feed": 0, "in_bbox": 0, "emitted": 0, "unchanged": 0, "quarantined": 0}

        try:
            payload = self.fetcher(self.feed_url)
            features = payload.get("features")
            if not isinstance(features, list):
                raise ValueError("USGS feed payload missing features list")
            stats["total_in_feed"] = len(features)

            bbox = self.rules["bbox"]
            for feat in features:
                # Filter out events strictly outside project bounding box before emitting,
                # while still quarantining malformed features that lack parseable coordinates.
                rec, quar = normalize_usgs_feature(
                    feat,
                    source="usgs_feed",
                    mode="live",
                    ingested_at_utc=now_utc,
                    rules=self.rules,
                )
                if quar is not None:
                    self.publisher.publish(
                        self.quarantine_topic,
                        key=quar.get("source_event_id") or "corrupt",
                        value=quar,
                    )
                    stats["quarantined"] += 1
                    continue
                assert rec is not None

                if not is_in_bbox(rec["lat"], rec["lon"], bbox):
                    continue
                if rec["source_attributes"].get("event_type") != self.rules["catalog_filter"]["event_type"]:
                    continue

                stats["in_bbox"] += 1
                eid = rec["source_event_id"]
                if self._seen_signatures.get(eid) == rec["payload_hash"]:
                    stats["unchanged"] += 1
                    continue

                self.publisher.publish(self.live_topic, key=eid, value=rec)
                self._seen_signatures[eid] = rec["payload_hash"]
                stats["emitted"] += 1

            self.publisher.flush()

            with self.metrics._lock:
                self.metrics.polls_success += 1
                self.metrics.consecutive_failures = 0
                self.metrics.last_success_epoch = time.time()
                self.metrics.events_emitted += stats["emitted"]
                self.metrics.events_skipped_unchanged += stats["unchanged"]
                self.metrics.events_quarantined += stats["quarantined"]
                self.metrics.last_poll_duration_seconds = time.monotonic() - t0

            if self.state_store is not None:
                self.state_store.record_success(self.feed_name, self.poll_interval, stats["in_bbox"], now_utc)
            return stats
        except Exception as exc:
            with self.metrics._lock:
                self.metrics.polls_failure += 1
                self.metrics.consecutive_failures += 1
                self.metrics.last_poll_duration_seconds = time.monotonic() - t0
            if self.state_store is not None:
                try:
                    self.state_store.record_failure(self.feed_name, self.poll_interval, str(exc), now_utc)
                except Exception:
                    pass
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description="Magnitara USGS 4.5_day Feed Collector")
    parser.add_argument("--feed-url", default=os.environ.get("USGS_FEED_URL", DEFAULT_FEED_URL))
    parser.add_argument("--feed-name", default=os.environ.get("FEED_NAME", "usgs_4.5_day"))
    parser.add_argument("--kafka", default=os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"))
    parser.add_argument("--live-topic", default=os.environ.get("KAFKA_LIVE_TOPIC", "magnitara.events.live"))
    parser.add_argument(
        "--quarantine-topic", default=os.environ.get("KAFKA_QUARANTINE_TOPIC", "magnitara.events.quarantine")
    )
    parser.add_argument("--dsn", default=os.environ.get("DATABASE_URL", ""))
    parser.add_argument("--rules", type=Path, default=ROOT / "config/region_mapping_v1.json")
    parser.add_argument("--interval", type=int, default=int(os.environ.get("POLL_INTERVAL_SECONDS", "60")))
    parser.add_argument("--metrics-port", type=int, default=int(os.environ.get("METRICS_PORT", "9101")))
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    rules = load_rules(args.rules)
    metrics = CollectorMetrics()
    if not args.once:
        start_metrics_server(metrics, args.metrics_port)

    publisher = KafkaMessagePublisher(
        args.kafka,
        ensure_topics=(args.live_topic, args.quarantine_topic, "magnitara.events.replay"),
    )
    state_store = PostgresPollStateStore(args.dsn) if args.dsn else None
    collector = FeedCollector(
        feed_url=args.feed_url,
        feed_name=args.feed_name,
        live_topic=args.live_topic,
        quarantine_topic=args.quarantine_topic,
        poll_interval=args.interval,
        rules=rules,
        publisher=publisher,
        state_store=state_store,
        metrics=metrics,
    )

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    while not stop.is_set():
        try:
            stats = collector.poll_once()
            print(f"[collector] poll ok: {stats}", flush=True)
        except Exception as exc:
            print(f"[collector] poll failed: {exc}", file=sys.stderr, flush=True)
        if args.once:
            break
        stop.wait(timeout=args.interval)


if __name__ == "__main__":
    main()
