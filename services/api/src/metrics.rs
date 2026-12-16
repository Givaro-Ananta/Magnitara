//! Lightweight Prometheus text metrics for Magnitara API (no external registry bloat).

use std::collections::BTreeMap;
use std::sync::{Mutex, OnceLock};
use std::time::Instant;

struct MetricsState {
    started_at: Instant,
    requests: BTreeMap<(&'static str, u16), u64>,
    duration_sum_secs: BTreeMap<&'static str, f64>,
    duration_count: BTreeMap<&'static str, u64>,
}

static METRICS: OnceLock<Mutex<MetricsState>> = OnceLock::new();

fn state() -> &'static Mutex<MetricsState> {
    METRICS.get_or_init(|| {
        Mutex::new(MetricsState {
            started_at: Instant::now(),
            requests: BTreeMap::new(),
            duration_sum_secs: BTreeMap::new(),
            duration_count: BTreeMap::new(),
        })
    })
}

pub fn record_request(endpoint: &'static str, status: u16, elapsed_secs: f64) {
    if let Ok(mut guard) = state().lock() {
        *guard.requests.entry((endpoint, status)).or_insert(0) += 1;
        *guard.duration_sum_secs.entry(endpoint).or_insert(0.0) += elapsed_secs;
        *guard.duration_count.entry(endpoint).or_insert(0) += 1;
    }
}

pub fn render_prometheus() -> String {
    let mut out = String::with_capacity(1024);
    if let Ok(guard) = state().lock() {
        let uptime = guard.started_at.elapsed().as_secs_f64();
        out.push_str("# HELP magnitara_api_uptime_seconds API process uptime in seconds.\n");
        out.push_str("# TYPE magnitara_api_uptime_seconds gauge\n");
        out.push_str(&format!("magnitara_api_uptime_seconds {uptime:.3}\n"));

        out.push_str("# HELP magnitara_api_requests_total Total HTTP API requests by endpoint and status.\n");
        out.push_str("# TYPE magnitara_api_requests_total counter\n");
        for ((endpoint, status), count) in &guard.requests {
            out.push_str(&format!(
                "magnitara_api_requests_total{{endpoint=\"{endpoint}\",status=\"{status}\"}} {count}\n"
            ));
        }

        out.push_str("# HELP magnitara_api_request_duration_seconds_sum Cumulative request latency in seconds.\n");
        out.push_str("# TYPE magnitara_api_request_duration_seconds_sum counter\n");
        for (endpoint, sum) in &guard.duration_sum_secs {
            out.push_str(&format!(
                "magnitara_api_request_duration_seconds_sum{{endpoint=\"{endpoint}\"}} {sum:.6}\n"
            ));
        }

        out.push_str("# HELP magnitara_api_request_duration_seconds_count Count of timed requests by endpoint.\n");
        out.push_str("# TYPE magnitara_api_request_duration_seconds_count counter\n");
        for (endpoint, count) in &guard.duration_count {
            out.push_str(&format!(
                "magnitara_api_request_duration_seconds_count{{endpoint=\"{endpoint}\"}} {count}\n"
            ));
        }
    }
    out
}
