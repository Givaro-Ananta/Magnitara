"""Stage 5 End-to-End Verification & Benchmark Runner for Magnitara.

Measures against the live 11-service stack:
1. Full-dataset API query & aggregation latency (p50 / p95 / p99 vs PRD <= 1.0 s target).
2. Container RAM footprint & OOM status across all 11 services (vs PRD <= 6.0 GiB target).
3. Isolated replay stress test (>= 1,000 events @ 10 events/s, with duplicate + out-of-order revisions),
   measuring ingest-to-API visibility latency (vs PRD p95 <= 30 s target) and zero production leakage.
4. Prometheus scrape targets, Grafana provisioned dashboard, live USGS feed status, and Airflow DAG health.
"""

from __future__ import annotations

import argparse
import base64
import json
import math
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg2

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[rank], 3)


def http_get_json(url: str, *, headers: dict[str, str] | None = None, timeout: float = 15.0) -> tuple[int, Any, float]:
    req = urllib.request.Request(url, headers=headers or {})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return resp.status, json.loads(raw.decode("utf-8")), elapsed_ms


def parse_docker_mem_mib(raw: str) -> float:
    token = raw.strip().split("/")[0].strip()
    if token.endswith("GiB"):
        return float(token[:-3]) * 1024.0
    if token.endswith("MiB"):
        return float(token[:-3])
    if token.endswith("KiB"):
        return float(token[:-3]) / 1024.0
    if token.endswith("GB"):
        return float(token[:-2]) * 953.674
    if token.endswith("MB"):
        return float(token[:-2]) * 0.953674
    if token.endswith("B"):
        return float(token[:-1]) / (1024.0 * 1024.0)
    return 0.0


def parse_docker_limit_mib(raw: str) -> float:
    parts = raw.strip().split("/")
    if len(parts) < 2:
        return 0.0
    return parse_docker_mem_mib(parts[1])


def benchmark_api_queries(api_base: str, iterations: int = 30) -> dict[str, Any]:
    full_qs = "dataset=production&start=2016-01-01T00:00:00Z&end=2026-12-15T16:17:11.230Z"
    endpoints = [
        ("health", "/health"),
        ("feed_status", "/api/v1/feed-status"),
        ("events_geojson_full", f"/api/v1/events?{full_qs}&format=geojson"),
        ("events_list_page1", f"/api/v1/events?{full_qs}&format=list&page=1&per_page=25"),
        ("event_detail", "/api/v1/events/usgs_fdsn/us6000slss?dataset=production"),
        ("analytics_summary_full", f"/api/v1/analytics/summary?{full_qs}"),
        ("analytics_regions_full", f"/api/v1/analytics/regions?{full_qs}"),
        ("analytics_distributions_full", f"/api/v1/analytics/distributions?{full_qs}"),
        ("analytics_trends_year", f"/api/v1/analytics/trends?{full_qs}&granularity=year"),
        ("analytics_trends_month", f"/api/v1/analytics/trends?{full_qs}&granularity=month"),
        ("analytics_grid_2deg", f"/api/v1/analytics/grid?{full_qs}&step=2"),
        ("analytics_summary_filtered", f"/api/v1/analytics/summary?{full_qs}&region=Papua&mag_band=5.0-%3C6.0"),
    ]

    results: dict[str, Any] = {}
    all_pass = True

    for name, path in endpoints:
        url = f"{api_base.rstrip('/')}{path}"
        # Warmup 1 request to avoid measuring first-connection handshake noise.
        http_get_json(url)
        samples: list[float] = []
        last_status = 0
        sample_count = None
        for _ in range(iterations):
            status, body, ms = http_get_json(url)
            last_status = status
            samples.append(ms)
            if isinstance(body, dict):
                if "count" in body:
                    sample_count = body["count"]
                elif "total_events" in body:
                    sample_count = body["total_events"]
                elif "total" in body:
                    sample_count = body["total"]
        p50 = percentile(samples, 50)
        p95 = percentile(samples, 95)
        p99 = percentile(samples, 99)
        passed = last_status == 200 and p95 <= 1000.0
        if not passed:
            all_pass = False
        results[name] = {
            "path": path,
            "iterations": iterations,
            "status": last_status,
            "record_count": sample_count,
            "p50_ms": p50,
            "p95_ms": p95,
            "p99_ms": p99,
            "max_ms": round(max(samples), 3),
            "sla_p95_le_1000ms": passed,
        }

    return {
        "iterations_per_endpoint": iterations,
        "all_endpoints_pass_p95_le_1s": all_pass,
        "endpoints": results,
    }


def docker_cmd(docker_context: str | None, *args: str) -> list[str]:
    base = ["docker"]
    if docker_context:
        base.extend(["--context", docker_context])
    base.extend(args)
    return base


def measure_container_ram(docker_context: str | None = None) -> dict[str, Any]:
    out = subprocess.check_output(
        docker_cmd(docker_context, "stats", "--no-stream", "--format", "{{json .}}"),
        text=True,
    )
    containers: list[dict[str, Any]] = []
    total_mib = 0.0
    total_limit_mib = 0.0
    any_oom = False

    for line in out.strip().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        name = row.get("Name", "")
        if not name.startswith("magnitara-"):
            continue
        mem_mib = round(parse_docker_mem_mib(row.get("MemUsage", "0MiB / 0MiB")), 2)
        lim_mib = round(parse_docker_limit_mib(row.get("MemUsage", "0MiB / 0MiB")), 2)
        oom = subprocess.check_output(
            docker_cmd(docker_context, "inspect", "--format", "{{.State.OOMKilled}}", name),
            text=True,
        ).strip().lower() == "true"
        if oom:
            any_oom = True
        total_mib += mem_mib
        total_limit_mib += lim_mib
        containers.append(
            {
                "name": name,
                "mem_usage_mib": mem_mib,
                "mem_limit_mib": lim_mib,
                "mem_perc": row.get("MemPerc", ""),
                "cpu_perc": row.get("CPUPerc", ""),
                "oom_killed": oom,
            }
        )

    containers.sort(key=lambda c: c["name"])
    total_gib = round(total_mib / 1024.0, 3)
    return {
        "running_magnitara_containers": len(containers),
        "total_mem_usage_mib": round(total_mib, 2),
        "total_mem_usage_gib": total_gib,
        "total_mem_limit_mib": round(total_limit_mib, 2),
        "any_oom_killed": any_oom,
        "within_6gib_budget": total_gib <= 6.0 and not any_oom,
        "containers": containers,
    }


def benchmark_replay_ingest(
    *,
    api_base: str,
    dsn: str,
    kafka_container: str,
    docker_context: str | None = None,
    count: int = 1000,
    rate_eps: float = 10.0,
) -> dict[str, Any]:
    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM public.events_current")
            prod_before = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM public.events_current WHERE mode IN ('replay', 'synthetic')")
            prod_replay_before = cur.fetchone()[0]
            cur.execute("TRUNCATE TABLE replay.event_revisions, replay.events_current RESTART IDENTITY")
    finally:
        conn.close()

    # Load first archived record to verify deterministic out-of-order revision handling.
    archive_path = ROOT / "data/curated/usgs_2016_2026_normalized.jsonl"
    with open(archive_path, "r", encoding="utf-8") as f:
        first_rec = json.loads(f.readline())
    rev_event_id = first_rec["source_event_id"]
    rev_expected_mag = round(first_rec["magnitude"] + 0.2, 2)

    seen_at_api: dict[str, tuple[float, str]] = {}
    stop_polling = threading.Event()

    def _poll_replay_api() -> None:
        while not stop_polling.is_set():
            try:
                page = 1
                while True:
                    url = (
                        f"{api_base.rstrip('/')}/api/v1/events"
                        f"?dataset=replay&start=2016-01-01T00:00:00Z&end=2026-12-31T23:59:59Z"
                        f"&format=list&page={page}&per_page=200"
                    )
                    status, body, _ = http_get_json(url, timeout=10.0)
                    now_epoch = time.time()
                    if status != 200:
                        break
                    items = body.get("items", [])
                    for item in items:
                        eid = item["source_event_id"]
                        if eid not in seen_at_api:
                            seen_at_api[eid] = (now_epoch, item["ingested_at_utc"])
                    if len(items) < 200 or page * 200 >= body.get("total", 0):
                        break
                    page += 1
            except Exception:
                pass
            time.sleep(0.5)

    poller = threading.Thread(target=_poll_replay_api, daemon=True)
    poller.start()

    # Emit replay stream inside collector container so it reaches kafka:9092 directly on the compose network.
    producer_cmd = docker_cmd(
        docker_context,
        "exec",
        kafka_container,
        "python3",
        "services/collector/replay_producer.py",
        "--input",
        "/opt/magnitara/data/curated/usgs_2016_2026_normalized.jsonl",
        "--kafka",
        "kafka:9092",
        "--topic",
        "magnitara.events.replay",
        "--rate",
        str(rate_eps),
        "--count",
        str(count),
        "--mode",
        "replay",
        "--with-revisions",
    )
    producer_raw = subprocess.check_output(producer_cmd, text=True)
    producer_stats = json.loads(producer_raw)

    # Wait until Spark Streaming drains the remaining micro-batches into replay.events_current and API exposes them.
    # Because first 2 records produce 4 revision variants each (8 emitted -> 2 unique events), expected unique = count - 6.
    expected_min_unique = count - 6
    deadline = time.monotonic() + 60.0
    while time.monotonic() < deadline:
        if len(seen_at_api) >= expected_min_unique:
            break
        time.sleep(0.5)
    stop_polling.set()
    poller.join(timeout=5.0)

    latencies_sec: list[float] = []
    for seen_epoch, ingested_iso in seen_at_api.values():
        emit_epoch = datetime.fromisoformat(ingested_iso.replace("Z", "+00:00")).timestamp()
        latencies_sec.append(max(0.0, seen_epoch - emit_epoch))

    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM public.events_current")
            prod_after = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM public.events_current WHERE mode IN ('replay', 'synthetic')")
            prod_replay_after = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*), COUNT(DISTINCT (source, source_event_id)) FROM replay.events_current")
            replay_total, replay_distinct = cur.fetchone()
            cur.execute("SELECT COUNT(*) FROM replay.event_revisions")
            replay_revisions_total = cur.fetchone()[0]

            cur.execute(
                "SELECT magnitude::double precision, revision_count FROM replay.events_current WHERE source_event_id = %s",
                (rev_event_id,),
            )
            rev_cur_row = cur.fetchone()
            cur.execute(
                "SELECT COUNT(*) FROM replay.event_revisions WHERE source_event_id = %s",
                (rev_event_id,),
            )
            rev_hist_count = cur.fetchone()[0]
    finally:
        conn.close()

    p50_s = percentile(latencies_sec, 50)
    p95_s = percentile(latencies_sec, 95)
    p99_s = percentile(latencies_sec, 99)
    rev_passed = (
        rev_cur_row is not None
        and abs(rev_cur_row[0] - rev_expected_mag) < 1e-6
        and rev_hist_count == 3
    )

    return {
        "producer": producer_stats,
        "observed_unique_in_api": len(seen_at_api),
        "replay_events_current_rows": replay_total,
        "replay_events_current_distinct": replay_distinct,
        "replay_event_revisions_rows": replay_revisions_total,
        "zero_duplicates_in_replay_current": replay_total == replay_distinct and replay_total >= expected_min_unique,
        "production_events_before": prod_before,
        "production_events_after": prod_after,
        "production_replay_rows_before": prod_replay_before,
        "production_replay_rows_after": prod_replay_after,
        "zero_production_leakage": prod_replay_after == 0 and prod_before == prod_after,
        "out_of_order_revision_test": {
            "event_id": rev_event_id,
            "expected_winning_magnitude": rev_expected_mag,
            "actual_current_magnitude": rev_cur_row[0] if rev_cur_row else None,
            "actual_revision_rows": rev_hist_count,
            "expected_unique_revisions": 3,
            "passed": rev_passed,
        },
        "ingest_to_api_latency_seconds": {
            "samples": len(latencies_sec),
            "p50": p50_s,
            "p95": p95_s,
            "p99": p99_s,
            "max": round(max(latencies_sec), 3) if latencies_sec else 0.0,
            "sla_p95_le_30s": len(latencies_sec) >= expected_min_unique and p95_s <= 30.0,
        },
    }


def verify_observability_and_ops(
    *,
    api_base: str,
    prometheus_url: str,
    grafana_url: str,
    docker_context: str | None = None,
    grafana_user: str = "admin",
    grafana_pass: str = "magnitara_ops",
) -> dict[str, Any]:
    _, feed_status, _ = http_get_json(f"{api_base.rstrip('/')}/api/v1/feed-status")
    _, prom_targets, _ = http_get_json(f"{prometheus_url.rstrip('/')}/api/v1/targets")
    active_targets = [
        {
            "job": t.get("labels", {}).get("job"),
            "health": t.get("health"),
            "scrapeUrl": t.get("scrapeUrl"),
        }
        for t in prom_targets.get("data", {}).get("activeTargets", [])
    ]
    _, prom_api_q, _ = http_get_json(
        f"{prometheus_url.rstrip('/')}/api/v1/query?query={urllib.parse.quote('sum(magnitara_api_requests_total)')}"
    )
    _, prom_col_q, _ = http_get_json(
        f"{prometheus_url.rstrip('/')}/api/v1/query?query={urllib.parse.quote('sum(magnitara_collector_polls_total)')}"
    )

    auth_hdr = {
        "Authorization": "Basic "
        + base64.b64encode(f"{grafana_user}:{grafana_pass}".encode("utf-8")).decode("ascii")
    }
    _, graf_health, _ = http_get_json(f"{grafana_url.rstrip('/')}/api/health")
    _, graf_dash, _ = http_get_json(
        f"{grafana_url.rstrip('/')}/api/search?query=Magnitara",
        headers=auth_hdr,
    )

    airflow_dags = subprocess.check_output(
        docker_cmd(docker_context, "exec", "magnitara-airflow", "airflow", "dags", "list", "-o", "json"),
        text=True,
    )
    parsed_dags = json.loads(airflow_dags)

    return {
        "feed_status": feed_status,
        "prometheus_targets": active_targets,
        "prometheus_all_targets_up": all(t["health"] == "up" for t in active_targets) and len(active_targets) >= 3,
        "prometheus_api_requests_sample": prom_api_q.get("data", {}).get("result", []),
        "prometheus_collector_polls_sample": prom_col_q.get("data", {}).get("result", []),
        "grafana_health": graf_health,
        "grafana_dashboards": [{"uid": d.get("uid"), "title": d.get("title")} for d in graf_dash],
        "airflow_dags": [d.get("dag_id") for d in parsed_dags],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Magnitara Stage 5 Benchmark & Verification")
    parser.add_argument("--api-base", default="http://127.0.0.1:8080")
    parser.add_argument(
        "--dsn",
        default="postgresql://magnitara:magnitara_dev_change_me@127.0.0.1:5432/magnitara",
    )
    parser.add_argument("--prometheus", default="http://127.0.0.1:9090")
    parser.add_argument("--grafana", default="http://127.0.0.1:3001")
    parser.add_argument("--collector-container", default="magnitara-collector")
    parser.add_argument("--docker-context", default="default")
    parser.add_argument("--api-iterations", type=int, default=30)
    parser.add_argument("--replay-count", type=int, default=1000)
    parser.add_argument("--replay-rate", type=float, default=10.0)
    parser.add_argument("--skip-replay", action="store_true")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "data/manifests/stage5_benchmark_v1.json",
    )
    args = parser.parse_args()

    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "api_benchmark": benchmark_api_queries(args.api_base, iterations=args.api_iterations),
        "container_ram": measure_container_ram(docker_context=args.docker_context),
        "observability_and_ops": verify_observability_and_ops(
            api_base=args.api_base,
            prometheus_url=args.prometheus,
            grafana_url=args.grafana,
            docker_context=args.docker_context,
        ),
    }
    if not args.skip_replay:
        report["replay_benchmark"] = benchmark_replay_ingest(
            api_base=args.api_base,
            dsn=args.dsn,
            kafka_container=args.collector_container,
            docker_context=args.docker_context,
            count=args.replay_count,
            rate_eps=args.replay_rate,
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
