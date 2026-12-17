//! Read-only REST HTTP handlers for Magnitara API (Service #8).

use std::collections::BTreeMap;
use std::time::Instant;

use laravel::axum::extract::Query as AxumQuery;
use laravel::axum::http::header;
use laravel::db;
use laravel::prelude::*;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::filters::{DatasetNamespace, SharedFilterParams, SqlParam, bind_params};
use crate::metrics;

const ALL_REGION_CATEGORIES: [&str; 10] = [
    "Sumatra",
    "Jawa",
    "Kalimantan",
    "Sulawesi",
    "Bali–Nusa Tenggara",
    "Maluku",
    "Papua",
    "Negara tetangga",
    "Lepas pantai",
    "Tidak terpetakan",
];

const IDN_MAINLAND_GROUPS: [&str; 7] = [
    "Sumatra",
    "Jawa",
    "Kalimantan",
    "Sulawesi",
    "Bali–Nusa Tenggara",
    "Maluku",
    "Papua",
];

const ALL_MAG_BANDS: [&str; 4] = ["4.5-<5.0", "5.0-<6.0", "6.0-<7.0", ">=7.0"];
const ALL_DEPTH_BANDS: [&str; 4] = ["dangkal", "menengah", "dalam", "tidak_diketahui"];

fn partial_year_config() -> (i32, String) {
    let year = std::env::var("PARTIAL_YEAR")
        .ok()
        .and_then(|s| s.parse::<i32>().ok())
        .unwrap_or(2026);
    let cutoff = std::env::var("PARTIAL_YEAR_CUTOFF_UTC")
        .unwrap_or_else(|_| "2026-12-15T16:17:11.230Z".to_owned());
    (year, cutoff)
}

#[derive(Debug, Deserialize)]
pub struct EventsQuery {
    #[serde(flatten)]
    pub filter: SharedFilterParams,
    pub format: Option<String>,
    pub page: Option<i64>,
    pub per_page: Option<i64>,
    pub map_limit: Option<i64>,
}

#[derive(Debug, Deserialize)]
pub struct DetailQuery {
    pub dataset: Option<String>,
}

#[derive(Debug, Deserialize)]
pub struct TrendsQuery {
    #[serde(flatten)]
    pub filter: SharedFilterParams,
    pub granularity: Option<String>,
}

#[derive(Debug, Deserialize)]
pub struct GridQuery {
    #[serde(flatten)]
    pub filter: SharedFilterParams,
    pub step: Option<i32>,
}

#[derive(Debug, Deserialize)]
pub struct ExportQuery {
    #[serde(flatten)]
    pub filter: SharedFilterParams,
    pub format: Option<String>,
}

pub fn resolve_export_format(raw: Option<&str>) -> &'static str {
    match raw.map(str::trim).map(str::to_ascii_lowercase).as_deref() {
        Some("geojson") => "geojson",
        _ => "csv",
    }
}

pub fn escape_csv_cell(raw: &str) -> String {
    if raw.contains([',', '"', '\n', '\r']) {
        format!("\"{}\"", raw.replace('"', "\"\""))
    } else {
        raw.to_owned()
    }
}

#[derive(Debug, Clone, Serialize)]
pub struct GridDensityMetrics {
    pub step_deg: i32,
    pub total_grid_cells: usize,
    pub occupied_cells: usize,
    pub empty_cells: usize,
    pub occupancy_pct: f64,
    pub sparsity_pct: f64,
    pub total_events: i64,
    pub mean_events_per_occupied_cell: f64,
    pub median_events_per_occupied_cell: f64,
    pub p90_events_per_occupied_cell: f64,
    pub max_events_in_cell: i64,
}

pub fn compute_grid_density_stats(
    step_deg: i32,
    total_grid_cells: usize,
    counts: &[i64],
) -> GridDensityMetrics {
    let occupied_cells = counts.len();
    let empty_cells = total_grid_cells.saturating_sub(occupied_cells);
    let total_events: i64 = counts.iter().sum();

    let round2 = |v: f64| -> f64 { (v * 100.0).round() / 100.0 };
    let occupancy_pct = if total_grid_cells > 0 {
        round2((occupied_cells as f64) * 100.0 / (total_grid_cells as f64))
    } else {
        0.0
    };
    let sparsity_pct = if total_grid_cells > 0 {
        round2(100.0 - occupancy_pct)
    } else {
        0.0
    };

    if occupied_cells == 0 {
        return GridDensityMetrics {
            step_deg,
            total_grid_cells,
            occupied_cells: 0,
            empty_cells,
            occupancy_pct: 0.0,
            sparsity_pct: if total_grid_cells > 0 { 100.0 } else { 0.0 },
            total_events: 0,
            mean_events_per_occupied_cell: 0.0,
            median_events_per_occupied_cell: 0.0,
            p90_events_per_occupied_cell: 0.0,
            max_events_in_cell: 0,
        };
    }

    let mut sorted = counts.to_vec();
    sorted.sort_unstable();
    let mean = round2((total_events as f64) / (occupied_cells as f64));
    let median = if occupied_cells % 2 == 1 {
        sorted[occupied_cells / 2] as f64
    } else {
        round2(((sorted[occupied_cells / 2 - 1] + sorted[occupied_cells / 2]) as f64) / 2.0)
    };
    let p90_idx = (((occupied_cells as f64) * 0.90).ceil() as usize)
        .saturating_sub(1)
        .min(occupied_cells - 1);
    let p90 = sorted[p90_idx] as f64;
    let max_cell = *sorted.last().unwrap_or(&0);

    GridDensityMetrics {
        step_deg,
        total_grid_cells,
        occupied_cells,
        empty_cells,
        occupancy_pct,
        sparsity_pct,
        total_events,
        mean_events_per_occupied_cell: mean,
        median_events_per_occupied_cell: median,
        p90_events_per_occupied_cell: p90,
        max_events_in_cell: max_cell,
    }
}

#[derive(Debug, Deserialize)]
pub struct NearestIslandsQuery {
    #[serde(flatten)]
    pub filter: SharedFilterParams,
    pub max_distance_km: Option<f64>,
    pub unbounded: Option<bool>,
}

pub fn resolve_threshold_km(max_distance_km: Option<f64>, unbounded: Option<bool>) -> Option<f64> {
    if unbounded == Some(true) {
        return None;
    }
    match max_distance_km {
        Some(v) if v.is_finite() && v > 0.0 => Some(v.clamp(1.0, 5000.0)),
        _ => Some(100.0),
    }
}

#[derive(Debug, Serialize)]
pub struct EventItem {
    pub source: String,
    pub source_event_id: String,
    pub event_time_utc: String,
    pub source_updated_at: Option<String>,
    pub ingested_at_utc: String,
    pub lat: f64,
    pub lon: f64,
    pub depth_km: Option<f64>,
    pub magnitude: Option<f64>,
    pub magnitude_type: Option<String>,
    pub source_url: Option<String>,
    pub mode: String,
    pub mag_band: String,
    pub depth_band: String,
    pub is_depth_extreme: bool,
    pub region_group: String,
    pub region_code: String,
    pub region_name: Option<String>,
    pub country_iso: Option<String>,
    pub nearest_island_group: Option<String>,
    pub nearest_island_name: Option<String>,
    pub nearest_island_distance_km: Option<f64>,
    pub revision_count: i32,
    pub place: Option<String>,
    pub review_status: Option<String>,
}

pub async fn health() -> Response {
    let t0 = Instant::now();
    let db_ok = match db::default_connection() {
        Ok(conn) => conn.query("SELECT 1").scalar::<i32>().await.is_ok(),
        Err(_) => false,
    };
    let status = if db_ok {
        StatusCode::OK
    } else {
        StatusCode::SERVICE_UNAVAILABLE
    };
    metrics::record_request("health", status.as_u16(), t0.elapsed().as_secs_f64());
    (
        status,
        Json(json!({
            "status": if db_ok { "ok" } else { "degraded" },
            "service": "magnitara-api",
            "database": if db_ok { "ok" } else { "unreachable" }
        })),
    )
        .into_response()
}

pub async fn prometheus_metrics() -> Response {
    let body = metrics::render_prometheus();
    (
        StatusCode::OK,
        [(header::CONTENT_TYPE, "text/plain; version=0.0.4; charset=utf-8")],
        body,
    )
        .into_response()
}

#[derive(Debug, Serialize)]
struct GeoJsonPoint {
    #[serde(rename = "type")]
    geom_type: &'static str,
    coordinates: (f64, f64, Option<f64>),
}

#[derive(Debug, Serialize)]
struct GeoJsonProps {
    source: String,
    source_event_id: String,
    event_time_utc: String,
    magnitude: Option<f64>,
    magnitude_type: Option<String>,
    depth_km: Option<f64>,
    mag_band: String,
    depth_band: String,
    is_depth_extreme: bool,
    region_group: String,
    region_name: Option<String>,
    nearest_island_group: Option<String>,
    nearest_island_name: Option<String>,
    nearest_island_distance_km: Option<f64>,
    place: Option<String>,
}

#[derive(Debug, Serialize)]
struct GeoJsonFeature {
    #[serde(rename = "type")]
    feature_type: &'static str,
    id: String,
    geometry: GeoJsonPoint,
    properties: GeoJsonProps,
}

#[derive(Debug, Serialize)]
struct GeoJsonFeatureCollection {
    #[serde(rename = "type")]
    collection_type: &'static str,
    dataset: &'static str,
    count: usize,
    features: Vec<GeoJsonFeature>,
}

pub async fn list_events(AxumQuery(q): AxumQuery<EventsQuery>) -> laravel::Result<Response> {
    let t0 = Instant::now();
    let built = q.filter.build();
    let table = built.namespace.events_current_table();
    let conn = db::default_connection()?;

    let format = q.format.as_deref().unwrap_or("list");
    if format == "geojson" {
        let map_limit = q.map_limit.unwrap_or(25_000).clamp(1, 30_000);
        let mut params = built.params.clone();
        params.push(SqlParam::Int(map_limit));
        let sql = format!(
            "SELECT source, source_event_id, \
                    to_char(event_time_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS event_time_utc, \
                    lat, lon, depth_km, magnitude, magnitude_type, mag_band, depth_band, \
                    is_depth_extreme, region_group, region_name, \
                    nearest_island_group, nearest_island_name, nearest_island_distance_km, \
                    source_attributes->>'place' AS place \
             FROM {table} \
             WHERE {} \
             ORDER BY event_time_utc DESC \
             LIMIT ${}",
            built.where_sql,
            params.len()
        );
        let rows = bind_params(conn.query(db::AssertSqlSafe(sql)), &params)
            .select()
            .await?;

        let mut features = Vec::with_capacity(rows.len());
        for r in rows {
            let lon: f64 = r.try_get("lon")?;
            let lat: f64 = r.try_get("lat")?;
            let depth_km: Option<f64> = r.try_get("depth_km")?;
            let event_id: String = r.try_get("source_event_id")?;
            features.push(GeoJsonFeature {
                feature_type: "Feature",
                id: event_id.clone(),
                geometry: GeoJsonPoint {
                    geom_type: "Point",
                    coordinates: (lon, lat, depth_km),
                },
                properties: GeoJsonProps {
                    source: r.try_get("source")?,
                    source_event_id: event_id,
                    event_time_utc: r.try_get("event_time_utc")?,
                    magnitude: r.try_get("magnitude")?,
                    magnitude_type: r.try_get("magnitude_type")?,
                    depth_km,
                    mag_band: r.try_get("mag_band")?,
                    depth_band: r.try_get("depth_band")?,
                    is_depth_extreme: r.try_get("is_depth_extreme")?,
                    region_group: r.try_get("region_group")?,
                    region_name: r.try_get("region_name")?,
                    nearest_island_group: r.try_get("nearest_island_group")?,
                    nearest_island_name: r.try_get("nearest_island_name")?,
                    nearest_island_distance_km: r.try_get("nearest_island_distance_km")?,
                    place: r.try_get("place")?,
                },
            });
        }

        let payload = GeoJsonFeatureCollection {
            collection_type: "FeatureCollection",
            dataset: built.namespace.as_str(),
            count: features.len(),
            features,
        };
        metrics::record_request("events_geojson", 200, t0.elapsed().as_secs_f64());
        return Ok(Json(payload).into_response());
    }

    let page = q.page.unwrap_or(1).max(1);
    let per_page = q.per_page.unwrap_or(50).clamp(1, 200);
    let offset = (page - 1) * per_page;

    let count_sql = format!("SELECT COUNT(*)::bigint FROM {table} WHERE {}", built.where_sql);
    let total: i64 = bind_params(conn.query(db::AssertSqlSafe(count_sql)), &built.params)
        .scalar::<i64>()
        .await?
        .unwrap_or(0);

    let mut params = built.params.clone();
    params.push(SqlParam::Int(per_page));
    let lim_idx = params.len();
    params.push(SqlParam::Int(offset));
    let off_idx = params.len();

    let list_sql = format!(
        "SELECT source, source_event_id, \
                to_char(event_time_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS event_time_utc, \
                to_char(source_updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS source_updated_at, \
                to_char(ingested_at_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS ingested_at_utc, \
                lat, lon, depth_km, magnitude, magnitude_type, source_url, mode, \
                mag_band, depth_band, is_depth_extreme, region_group, region_code, region_name, \
                country_iso, nearest_island_group, nearest_island_name, nearest_island_distance_km, \
                revision_count, \
                source_attributes->>'place' AS place, \
                source_attributes->>'status' AS review_status \
         FROM {table} \
         WHERE {} \
         ORDER BY event_time_utc DESC \
         LIMIT ${lim_idx} OFFSET ${off_idx}",
        built.where_sql
    );

    let rows = bind_params(conn.query(db::AssertSqlSafe(list_sql)), &params)
        .select()
        .await?;

    let items: Vec<EventItem> = rows
        .into_iter()
        .map(|r| -> laravel::Result<EventItem> {
            Ok(EventItem {
                source: r.try_get("source")?,
                source_event_id: r.try_get("source_event_id")?,
                event_time_utc: r.try_get("event_time_utc")?,
                source_updated_at: r.try_get("source_updated_at")?,
                ingested_at_utc: r.try_get("ingested_at_utc")?,
                lat: r.try_get("lat")?,
                lon: r.try_get("lon")?,
                depth_km: r.try_get("depth_km")?,
                magnitude: r.try_get("magnitude")?,
                magnitude_type: r.try_get("magnitude_type")?,
                source_url: r.try_get("source_url")?,
                mode: r.try_get("mode")?,
                mag_band: r.try_get("mag_band")?,
                depth_band: r.try_get("depth_band")?,
                is_depth_extreme: r.try_get("is_depth_extreme")?,
                region_group: r.try_get("region_group")?,
                region_code: r.try_get("region_code")?,
                region_name: r.try_get("region_name")?,
                country_iso: r.try_get("country_iso")?,
                nearest_island_group: r.try_get("nearest_island_group")?,
                nearest_island_name: r.try_get("nearest_island_name")?,
                nearest_island_distance_km: r.try_get("nearest_island_distance_km")?,
                revision_count: r.try_get("revision_count")?,
                place: r.try_get("place")?,
                review_status: r.try_get("review_status")?,
            })
        })
        .collect::<laravel::Result<Vec<_>>>()?;

    metrics::record_request("events_list", 200, t0.elapsed().as_secs_f64());
    Ok(Json(json!({
        "dataset": built.namespace.as_str(),
        "total": total,
        "page": page,
        "per_page": per_page,
        "items": items
    }))
    .into_response())
}

pub async fn show_event(
    Params((source, source_event_id)): Params<(String, String)>,
    AxumQuery(q): AxumQuery<DetailQuery>,
) -> laravel::Result<Response> {
    let t0 = Instant::now();
    let ns = DatasetNamespace::from_opt(q.dataset.as_deref());
    let curr_table = ns.events_current_table();
    let rev_table = ns.event_revisions_table();
    let conn = db::default_connection()?;

    let sql = format!(
        "SELECT source, source_event_id, \
                to_char(event_time_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS event_time_utc, \
                to_char(source_updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS source_updated_at, \
                to_char(ingested_at_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS ingested_at_utc, \
                lat, lon, depth_km, magnitude, magnitude_type, source_url, mode, \
                mag_band, depth_band, is_depth_extreme, is_active, filter_eligible, \
                region_group, region_code, region_name, country_iso, \
                nearest_island_group, nearest_island_name, nearest_island_distance_km, \
                reference_version, rules_version, revision_count, \
                source_attributes::text AS source_attributes_json \
         FROM {curr_table} \
         WHERE source = $1 AND source_event_id = $2"
    );

    let maybe_row = conn
        .query(db::AssertSqlSafe(sql))
        .bind(source.clone())
        .bind(source_event_id.clone())
        .select_one()
        .await?;

    let Some(r) = maybe_row else {
        metrics::record_request("event_detail", 404, t0.elapsed().as_secs_f64());
        return Ok((StatusCode::NOT_FOUND, Json(json!({ "error": "event_not_found" }))).into_response());
    };

    let rev_sql = format!(
        "SELECT revision_id, \
                to_char(source_updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS source_updated_at, \
                to_char(ingested_at_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS ingested_at_utc, \
                magnitude, magnitude_type, depth_km, mode, payload_hash, is_active, filter_eligible \
         FROM {rev_table} \
         WHERE source = $1 AND source_event_id = $2 \
         ORDER BY source_updated_at DESC NULLS LAST, revision_id DESC"
    );
    let rev_rows = conn
        .query(db::AssertSqlSafe(rev_sql))
        .bind(source)
        .bind(source_event_id)
        .select()
        .await?;

    let revisions: Vec<Value> = rev_rows
        .into_iter()
        .map(|rv| -> laravel::Result<Value> {
            Ok(json!({
                "revision_id": rv.try_get::<i64>("revision_id")?,
                "source_updated_at": rv.try_get::<Option<String>>("source_updated_at")?,
                "ingested_at_utc": rv.try_get::<String>("ingested_at_utc")?,
                "magnitude": rv.try_get::<Option<f64>>("magnitude")?,
                "magnitude_type": rv.try_get::<Option<String>>("magnitude_type")?,
                "depth_km": rv.try_get::<Option<f64>>("depth_km")?,
                "mode": rv.try_get::<String>("mode")?,
                "payload_hash": rv.try_get::<String>("payload_hash")?,
                "is_active": rv.try_get::<bool>("is_active")?,
                "filter_eligible": rv.try_get::<bool>("filter_eligible")?
            }))
        })
        .collect::<laravel::Result<Vec<_>>>()?;

    let attrs_str: String = r.try_get("source_attributes_json")?;
    let attrs: Value = serde_json::from_str(&attrs_str).unwrap_or_else(|_| json!({}));

    metrics::record_request("event_detail", 200, t0.elapsed().as_secs_f64());
    Ok((
        StatusCode::OK,
        Json(json!({
            "dataset": ns.as_str(),
            "event": {
                "source": r.try_get::<String>("source")?,
                "source_event_id": r.try_get::<String>("source_event_id")?,
                "event_time_utc": r.try_get::<String>("event_time_utc")?,
                "source_updated_at": r.try_get::<Option<String>>("source_updated_at")?,
                "ingested_at_utc": r.try_get::<String>("ingested_at_utc")?,
                "lat": r.try_get::<f64>("lat")?,
                "lon": r.try_get::<f64>("lon")?,
                "depth_km": r.try_get::<Option<f64>>("depth_km")?,
                "magnitude": r.try_get::<Option<f64>>("magnitude")?,
                "magnitude_type": r.try_get::<Option<String>>("magnitude_type")?,
                "source_url": r.try_get::<Option<String>>("source_url")?,
                "mode": r.try_get::<String>("mode")?,
                "mag_band": r.try_get::<String>("mag_band")?,
                "depth_band": r.try_get::<String>("depth_band")?,
                "is_depth_extreme": r.try_get::<bool>("is_depth_extreme")?,
                "is_active": r.try_get::<bool>("is_active")?,
                "filter_eligible": r.try_get::<bool>("filter_eligible")?,
                "region_group": r.try_get::<String>("region_group")?,
                "region_code": r.try_get::<String>("region_code")?,
                "region_name": r.try_get::<Option<String>>("region_name")?,
                "country_iso": r.try_get::<Option<String>>("country_iso")?,
                "nearest_island_group": r.try_get::<Option<String>>("nearest_island_group")?,
                "nearest_island_name": r.try_get::<Option<String>>("nearest_island_name")?,
                "nearest_island_distance_km": r.try_get::<Option<f64>>("nearest_island_distance_km")?,
                "reference_version": r.try_get::<String>("reference_version")?,
                "rules_version": r.try_get::<String>("rules_version")?,
                "revision_count": r.try_get::<i32>("revision_count")?,
                "source_attributes": attrs
            },
            "revisions": revisions
        })),
    )
        .into_response())
}

pub async fn analytics_summary(
    AxumQuery(filter): AxumQuery<SharedFilterParams>,
) -> laravel::Result<Json<Value>> {
    let t0 = Instant::now();
    let built = filter.build();
    let table = built.namespace.events_current_table();
    let conn = db::default_connection()?;

    let sql = format!(
        "WITH filtered AS ( \
            SELECT event_time_utc, magnitude, depth_km, is_depth_extreme, country_iso, region_group \
            FROM {table} \
            WHERE {} \
         ) \
         SELECT \
            COUNT(*)::bigint AS total_events, \
            MAX(magnitude)::double precision AS max_magnitude, \
            (SELECT to_char(f2.event_time_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') \
             FROM filtered f2 WHERE f2.magnitude IS NOT NULL \
             ORDER BY f2.magnitude DESC, f2.event_time_utc DESC LIMIT 1) AS max_magnitude_time_utc, \
            MIN(magnitude)::double precision AS min_magnitude, \
            ROUND(AVG(magnitude)::numeric, 3)::double precision AS avg_magnitude, \
            MIN(depth_km)::double precision AS min_depth_km, \
            MAX(depth_km)::double precision AS max_depth_km, \
            percentile_cont(0.5) WITHIN GROUP (ORDER BY depth_km)::double precision AS median_depth_km, \
            COUNT(*) FILTER (WHERE depth_km IS NULL)::bigint AS null_depth_count, \
            COUNT(*) FILTER (WHERE is_depth_extreme)::bigint AS extreme_depth_count, \
            COUNT(*) FILTER (WHERE country_iso = 'IDN')::bigint AS indonesia_mainland_events, \
            COUNT(*) FILTER (WHERE region_group = 'Lepas pantai')::bigint AS offshore_events, \
            COUNT(*) FILTER (WHERE region_group = 'Negara tetangga')::bigint AS neighbor_events, \
            to_char(MAX(event_time_utc) AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS latest_event_time_utc \
         FROM filtered",
        built.where_sql
    );

    let r = bind_params(conn.query(db::AssertSqlSafe(sql)), &built.params)
        .select_one()
        .await?
        .ok_or_else(|| laravel::Error::msg("empty aggregate result"))?;

    let (partial_year, cutoff_utc) = partial_year_config();
    metrics::record_request("analytics_summary", 200, t0.elapsed().as_secs_f64());

    Ok(Json(json!({
        "dataset": built.namespace.as_str(),
        "total_events": r.try_get::<i64>("total_events")?,
        "max_magnitude": r.try_get::<Option<f64>>("max_magnitude")?,
        "max_magnitude_time_utc": r.try_get::<Option<String>>("max_magnitude_time_utc")?,
        "min_magnitude": r.try_get::<Option<f64>>("min_magnitude")?,
        "avg_magnitude": r.try_get::<Option<f64>>("avg_magnitude")?,
        "min_depth_km": r.try_get::<Option<f64>>("min_depth_km")?,
        "max_depth_km": r.try_get::<Option<f64>>("max_depth_km")?,
        "median_depth_km": r.try_get::<Option<f64>>("median_depth_km")?,
        "null_depth_count": r.try_get::<i64>("null_depth_count")?,
        "extreme_depth_count": r.try_get::<i64>("extreme_depth_count")?,
        "indonesia_mainland_events": r.try_get::<i64>("indonesia_mainland_events")?,
        "offshore_events": r.try_get::<i64>("offshore_events")?,
        "neighbor_events": r.try_get::<i64>("neighbor_events")?,
        "latest_event_time_utc": r.try_get::<Option<String>>("latest_event_time_utc")?,
        "partial_year_notice": {
            "year": partial_year,
            "is_partial": true,
            "cutoff_utc": cutoff_utc
        },
        "disclaimer": "Katalog gempa tercatat (bukan prediksi, peringatan tsunami, atau tingkat risiko)."
    })))
}

pub async fn analytics_regions(
    AxumQuery(filter): AxumQuery<SharedFilterParams>,
) -> laravel::Result<Json<Value>> {
    let t0 = Instant::now();
    let built = filter.build();
    let table = built.namespace.events_current_table();
    let conn = db::default_connection()?;

    let sql = format!(
        "SELECT region_group, COUNT(*)::bigint AS cnt \
         FROM {table} \
         WHERE {} \
         GROUP BY region_group",
        built.where_sql
    );
    let rows = bind_params(conn.query(db::AssertSqlSafe(sql)), &built.params)
        .select()
        .await?;

    let mut counts: BTreeMap<String, i64> = BTreeMap::new();
    let mut total: i64 = 0;
    for r in rows {
        let grp: String = r.try_get("region_group")?;
        let cnt: i64 = r.try_get("cnt")?;
        total += cnt;
        counts.insert(grp, cnt);
    }

    let mut all_categories: Vec<Value> = ALL_REGION_CATEGORIES
        .iter()
        .map(|&cat| {
            let cnt = *counts.get(cat).unwrap_or(&0);
            let pct = if total > 0 {
                ((cnt as f64) * 10_000.0 / (total as f64)).round() / 100.0
            } else {
                0.0
            };
            json!({
                "region_group": cat,
                "count": cnt,
                "proportion_pct": pct
            })
        })
        .collect();
    all_categories.sort_by(|a, b| {
        b["count"]
            .as_i64()
            .cmp(&a["count"].as_i64())
            .then_with(|| a["region_group"].as_str().cmp(&b["region_group"].as_str()))
    });

    let idn_total: i64 = IDN_MAINLAND_GROUPS
        .iter()
        .map(|&g| *counts.get(g).unwrap_or(&0))
        .sum();
    let mut idn_ranking: Vec<Value> = IDN_MAINLAND_GROUPS
        .iter()
        .map(|&g| {
            let cnt = *counts.get(g).unwrap_or(&0);
            let pct_mainland = if idn_total > 0 {
                ((cnt as f64) * 10_000.0 / (idn_total as f64)).round() / 100.0
            } else {
                0.0
            };
            let pct_all = if total > 0 {
                ((cnt as f64) * 10_000.0 / (total as f64)).round() / 100.0
            } else {
                0.0
            };
            json!({
                "region_group": g,
                "count": cnt,
                "pct_of_idn_mainland": pct_mainland,
                "pct_of_all_catalog": pct_all
            })
        })
        .collect();
    idn_ranking.sort_by(|a, b| {
        b["count"]
            .as_i64()
            .cmp(&a["count"].as_i64())
            .then_with(|| a["region_group"].as_str().cmp(&b["region_group"].as_str()))
    });

    let sum_categories: i64 = all_categories.iter().filter_map(|v| v["count"].as_i64()).sum();
    metrics::record_request("analytics_regions", 200, t0.elapsed().as_secs_f64());

    Ok(Json(json!({
        "dataset": built.namespace.as_str(),
        "total_events": total,
        "reconciled": sum_categories == total,
        "categories": all_categories,
        "indonesia_mainland": {
            "total": idn_total,
            "ranking": idn_ranking,
            "note": "Dominasi kategori Lepas pantai adalah wajar secara tektonik (zona subduksi laut); peringkat 7 kelompok wilayah hanya mewakili episenter di dalam poligon daratan Indonesia (GADM v4.1)."
        }
    })))
}

pub async fn analytics_distributions(
    AxumQuery(filter): AxumQuery<SharedFilterParams>,
) -> laravel::Result<Json<Value>> {
    let t0 = Instant::now();
    let built = filter.build();
    let table = built.namespace.events_current_table();
    let conn = db::default_connection()?;

    let mag_sql = format!(
        "SELECT mag_band, COUNT(*)::bigint AS cnt FROM {table} WHERE {} GROUP BY mag_band",
        built.where_sql
    );
    let depth_sql = format!(
        "SELECT depth_band, COUNT(*)::bigint AS cnt, \
                COUNT(*) FILTER (WHERE is_depth_extreme)::bigint AS extreme_cnt \
         FROM {table} WHERE {} GROUP BY depth_band",
        built.where_sql
    );

    let mag_rows = bind_params(conn.query(db::AssertSqlSafe(mag_sql)), &built.params)
        .select()
        .await?;
    let depth_rows = bind_params(conn.query(db::AssertSqlSafe(depth_sql)), &built.params)
        .select()
        .await?;

    let mut mag_map: BTreeMap<String, i64> = BTreeMap::new();
    let mut total_mag = 0_i64;
    for r in mag_rows {
        let k: String = r.try_get("mag_band")?;
        let c: i64 = r.try_get("cnt")?;
        total_mag += c;
        mag_map.insert(k, c);
    }

    let mut depth_map: BTreeMap<String, (i64, i64)> = BTreeMap::new();
    let mut total_depth = 0_i64;
    for r in depth_rows {
        let k: String = r.try_get("depth_band")?;
        let c: i64 = r.try_get("cnt")?;
        let ex: i64 = r.try_get("extreme_cnt")?;
        total_depth += c;
        depth_map.insert(k, (c, ex));
    }

    let magnitude_bands: Vec<Value> = ALL_MAG_BANDS
        .iter()
        .map(|&b| json!({ "band": b, "count": *mag_map.get(b).unwrap_or(&0) }))
        .collect();
    let depth_bands: Vec<Value> = ALL_DEPTH_BANDS
        .iter()
        .map(|&b| {
            let (c, ex) = *depth_map.get(b).unwrap_or(&(0, 0));
            json!({ "band": b, "count": c, "extreme_count": ex })
        })
        .collect();

    metrics::record_request("analytics_distributions", 200, t0.elapsed().as_secs_f64());
    Ok(Json(json!({
        "dataset": built.namespace.as_str(),
        "total_events": total_mag,
        "reconciled": total_mag == total_depth,
        "magnitude_bands": magnitude_bands,
        "depth_bands": depth_bands,
        "note": "Band magnitudo dan kedalaman bersifat deskriptif sesuai katalog, bukan kelas kerusakan atau risiko."
    })))
}

pub async fn analytics_trends(
    AxumQuery(q): AxumQuery<TrendsQuery>,
) -> laravel::Result<Json<Value>> {
    let t0 = Instant::now();
    let built = q.filter.build();
    let table = built.namespace.events_current_table();
    let conn = db::default_connection()?;

    let granularity = match q.granularity.as_deref() {
        Some("month") => "month",
        _ => "year",
    };
    let bucket_expr = if granularity == "month" {
        "to_char(event_time_utc AT TIME ZONE 'UTC', 'YYYY-MM')"
    } else {
        "to_char(event_time_utc AT TIME ZONE 'UTC', 'YYYY')"
    };

    let sql = format!(
        "SELECT {bucket_expr} AS bucket, region_group, COUNT(*)::bigint AS cnt \
         FROM {table} \
         WHERE {} \
         GROUP BY 1, 2 \
         ORDER BY 1 ASC, 2 ASC",
        built.where_sql
    );
    let rows = bind_params(conn.query(db::AssertSqlSafe(sql)), &built.params)
        .select()
        .await?;

    let mut grouped: BTreeMap<String, BTreeMap<String, i64>> = BTreeMap::new();
    for r in rows {
        let bucket: String = r.try_get("bucket")?;
        let reg: String = r.try_get("region_group")?;
        let cnt: i64 = r.try_get("cnt")?;
        *grouped.entry(bucket).or_default().entry(reg).or_insert(0) += cnt;
    }

    let (partial_year, cutoff_utc) = partial_year_config();
    let partial_prefix = partial_year.to_string();

    let series: Vec<Value> = grouped
        .into_iter()
        .map(|(bucket, by_region)| {
            let total: i64 = by_region.values().sum();
            let is_partial = bucket == partial_prefix || bucket.starts_with(&format!("{partial_prefix}-12"));
            json!({
                "period": bucket,
                "total": total,
                "is_partial": is_partial,
                "cutoff_utc": if is_partial { Value::String(cutoff_utc.clone()) } else { Value::Null },
                "by_region": by_region
            })
        })
        .collect();

    metrics::record_request("analytics_trends", 200, t0.elapsed().as_secs_f64());
    Ok(Json(json!({
        "dataset": built.namespace.as_str(),
        "granularity": granularity,
        "partial_year_notice": {
            "year": partial_year,
            "is_partial": true,
            "cutoff_utc": cutoff_utc
        },
        "series": series
    })))
}

pub async fn analytics_grid(AxumQuery(q): AxumQuery<GridQuery>) -> laravel::Result<Json<Value>> {
    let t0 = Instant::now();
    let built = q.filter.build();
    let table = built.namespace.events_current_table();
    let conn = db::default_connection()?;

    let step: i32 = match q.step {
        Some(4) => 4,
        _ => 2,
    };

    // Query at 2-degree base resolution once, then roll up cleanly into 4-degree cells
    // so both grid candidates share exact counts and sparsity comparison with one DB round-trip.
    let sql = format!(
        "SELECT \
            GREATEST(0, LEAST(FLOOR((lon - 94.0) / 2.0)::int, 23)) AS ix2, \
            GREATEST(0, LEAST(FLOOR((lat - (-12.0)) / 2.0)::int, 9)) AS iy2, \
            COUNT(*)::bigint AS cnt \
         FROM {table} \
         WHERE {} \
         GROUP BY 1, 2",
        built.where_sql
    );
    let rows = bind_params(conn.query(db::AssertSqlSafe(sql)), &built.params)
        .select()
        .await?;

    let mut cells_2: Vec<(i32, i32, i64)> = Vec::with_capacity(rows.len());
    let mut map_4: BTreeMap<(i32, i32), i64> = BTreeMap::new();

    for r in rows {
        let ix2: i32 = r.try_get("ix2")?;
        let iy2: i32 = r.try_get("iy2")?;
        let cnt: i64 = r.try_get("cnt")?;
        cells_2.push((ix2, iy2, cnt));
        *map_4.entry((ix2 / 2, iy2 / 2)).or_insert(0) += cnt;
    }

    cells_2.sort_by(|a, b| b.2.cmp(&a.2).then_with(|| a.0.cmp(&b.0)).then_with(|| a.1.cmp(&b.1)));
    let mut cells_4: Vec<(i32, i32, i64)> = map_4
        .into_iter()
        .map(|((ix, iy), cnt)| (ix, iy, cnt))
        .collect();
    cells_4.sort_by(|a, b| b.2.cmp(&a.2).then_with(|| a.0.cmp(&b.0)).then_with(|| a.1.cmp(&b.1)));

    let counts_2: Vec<i64> = cells_2.iter().map(|c| c.2).collect();
    let counts_4: Vec<i64> = cells_4.iter().map(|c| c.2).collect();
    let metrics_2 = compute_grid_density_stats(2, 24 * 10, &counts_2);
    let metrics_4 = compute_grid_density_stats(4, 12 * 5, &counts_4);

    let (active_cells, active_metrics) = if step == 4 {
        (&cells_4, &metrics_4)
    } else {
        (&cells_2, &metrics_2)
    };

    let cells: Vec<Value> = active_cells
        .iter()
        .map(|&(ix, iy, cnt)| {
            let min_lon = 94.0 + f64::from(ix * step);
            let min_lat = -12.0 + f64::from(iy * step);
            json!({
                "ix": ix,
                "iy": iy,
                "min_lon": min_lon,
                "max_lon": min_lon + f64::from(step),
                "min_lat": min_lat,
                "max_lat": min_lat + f64::from(step),
                "count": cnt
            })
        })
        .collect();

    metrics::record_request("analytics_grid", 200, t0.elapsed().as_secs_f64());
    Ok(Json(json!({
        "dataset": built.namespace.as_str(),
        "step_deg": step,
        "total_grid_cells": active_metrics.total_grid_cells,
        "occupied_cells": active_metrics.occupied_cells,
        "total_events": active_metrics.total_events,
        "metrics": active_metrics,
        "comparison": [metrics_2, metrics_4],
        "cells": cells
    })))
}

#[derive(Debug, Serialize)]
struct ExportGeoJsonProps {
    source: String,
    source_event_id: String,
    event_time_utc: String,
    magnitude: Option<f64>,
    magnitude_type: Option<String>,
    depth_km: Option<f64>,
    mag_band: String,
    depth_band: String,
    is_depth_extreme: bool,
    region_group: String,
    region_code: String,
    region_name: Option<String>,
    country_iso: Option<String>,
    nearest_island_group: Option<String>,
    nearest_island_name: Option<String>,
    nearest_island_distance_km: Option<f64>,
    place: Option<String>,
    source_url: Option<String>,
    mode: String,
}

#[derive(Debug, Serialize)]
struct ExportGeoJsonFeature {
    #[serde(rename = "type")]
    feature_type: &'static str,
    id: String,
    geometry: GeoJsonPoint,
    properties: ExportGeoJsonProps,
}

#[derive(Debug, Serialize)]
struct ExportGeoJsonMetadata {
    service: &'static str,
    dataset: &'static str,
    count: usize,
    disclaimer: &'static str,
}

#[derive(Debug, Serialize)]
struct ExportGeoJsonCollection {
    #[serde(rename = "type")]
    collection_type: &'static str,
    metadata: ExportGeoJsonMetadata,
    features: Vec<ExportGeoJsonFeature>,
}

pub async fn export_events(AxumQuery(q): AxumQuery<ExportQuery>) -> laravel::Result<Response> {
    let t0 = Instant::now();
    let built = q.filter.build();
    let table = built.namespace.events_current_table();
    let dataset = built.namespace.as_str();
    let fmt = resolve_export_format(q.format.as_deref());
    let conn = db::default_connection()?;

    let sql = format!(
        "SELECT source, source_event_id, \
                to_char(event_time_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS event_time_utc, \
                lat, lon, depth_km, magnitude, magnitude_type, mag_band, depth_band, \
                is_depth_extreme, region_group, region_code, region_name, country_iso, \
                nearest_island_group, nearest_island_name, nearest_island_distance_km, \
                source_attributes->>'place' AS place, source_url, mode \
         FROM {table} \
         WHERE {} \
         ORDER BY event_time_utc DESC \
         LIMIT 30000",
        built.where_sql
    );
    let rows = bind_params(conn.query(db::AssertSqlSafe(sql)), &built.params)
        .select()
        .await?;

    if fmt == "geojson" {
        let mut features: Vec<ExportGeoJsonFeature> = Vec::with_capacity(rows.len());
        for r in rows {
            let lon: f64 = r.try_get("lon")?;
            let lat: f64 = r.try_get("lat")?;
            let depth_km: Option<f64> = r.try_get("depth_km")?;
            let event_id: String = r.try_get("source_event_id")?;
            features.push(ExportGeoJsonFeature {
                feature_type: "Feature",
                id: event_id.clone(),
                geometry: GeoJsonPoint {
                    geom_type: "Point",
                    coordinates: (lon, lat, depth_km),
                },
                properties: ExportGeoJsonProps {
                    source: r.try_get("source")?,
                    source_event_id: event_id,
                    event_time_utc: r.try_get("event_time_utc")?,
                    magnitude: r.try_get("magnitude")?,
                    magnitude_type: r.try_get("magnitude_type")?,
                    depth_km,
                    mag_band: r.try_get("mag_band")?,
                    depth_band: r.try_get("depth_band")?,
                    is_depth_extreme: r.try_get("is_depth_extreme")?,
                    region_group: r.try_get("region_group")?,
                    region_code: r.try_get("region_code")?,
                    region_name: r.try_get("region_name")?,
                    country_iso: r.try_get("country_iso")?,
                    nearest_island_group: r.try_get("nearest_island_group")?,
                    nearest_island_name: r.try_get("nearest_island_name")?,
                    nearest_island_distance_km: r.try_get("nearest_island_distance_km")?,
                    place: r.try_get("place")?,
                    source_url: r.try_get("source_url")?,
                    mode: r.try_get("mode")?,
                },
            });
        }
        let payload = ExportGeoJsonCollection {
            collection_type: "FeatureCollection",
            metadata: ExportGeoJsonMetadata {
                service: "Magnitara",
                dataset,
                count: features.len(),
                disclaimer: "Katalog gempa USGS tercatat (M >= 4,5). Bukan prediksi gempa, bukan peringatan dini tsunami, dan bukan tingkat bahaya.",
            },
            features,
        };
        let body = serde_json::to_string(&payload)
            .map_err(|e| laravel::Error::msg(format!("geojson export serialize error: {e}")))?;

        let filename = format!("attachment; filename=\"magnitara-events-{dataset}.geojson\"");
        metrics::record_request("events_export_geojson", 200, t0.elapsed().as_secs_f64());
        return Ok((
            StatusCode::OK,
            [
                (header::CONTENT_TYPE, "application/geo+json; charset=utf-8".to_owned()),
                (header::CONTENT_DISPOSITION, filename),
            ],
            body,
        )
            .into_response());
    }

    let mut out = String::with_capacity(rows.len() * 192 + 256);
    out.push_str(
        "source,source_event_id,event_time_utc,lat,lon,depth_km,magnitude,magnitude_type,\
         mag_band,depth_band,is_depth_extreme,region_group,region_code,region_name,country_iso,\
         nearest_island_group,nearest_island_name,nearest_island_distance_km,place,source_url,mode\r\n",
    );

    let opt_f64 = |v: Option<f64>| v.map(|x| x.to_string()).unwrap_or_default();
    let opt_str = |v: Option<String>| v.map(|s| escape_csv_cell(&s)).unwrap_or_default();

    for r in rows {
        let fields = [
            escape_csv_cell(&r.try_get::<String>("source")?),
            escape_csv_cell(&r.try_get::<String>("source_event_id")?),
            escape_csv_cell(&r.try_get::<String>("event_time_utc")?),
            r.try_get::<f64>("lat")?.to_string(),
            r.try_get::<f64>("lon")?.to_string(),
            opt_f64(r.try_get::<Option<f64>>("depth_km")?),
            opt_f64(r.try_get::<Option<f64>>("magnitude")?),
            opt_str(r.try_get::<Option<String>>("magnitude_type")?),
            escape_csv_cell(&r.try_get::<String>("mag_band")?),
            escape_csv_cell(&r.try_get::<String>("depth_band")?),
            r.try_get::<bool>("is_depth_extreme")?.to_string(),
            escape_csv_cell(&r.try_get::<String>("region_group")?),
            escape_csv_cell(&r.try_get::<String>("region_code")?),
            opt_str(r.try_get::<Option<String>>("region_name")?),
            opt_str(r.try_get::<Option<String>>("country_iso")?),
            opt_str(r.try_get::<Option<String>>("nearest_island_group")?),
            opt_str(r.try_get::<Option<String>>("nearest_island_name")?),
            opt_f64(r.try_get::<Option<f64>>("nearest_island_distance_km")?),
            opt_str(r.try_get::<Option<String>>("place")?),
            opt_str(r.try_get::<Option<String>>("source_url")?),
            escape_csv_cell(&r.try_get::<String>("mode")?),
        ];
        out.push_str(&fields.join(","));
        out.push_str("\r\n");
    }

    let filename = format!("attachment; filename=\"magnitara-events-{dataset}.csv\"");
    metrics::record_request("events_export_csv", 200, t0.elapsed().as_secs_f64());
    Ok((
        StatusCode::OK,
        [
            (header::CONTENT_TYPE, "text/csv; charset=utf-8".to_owned()),
            (header::CONTENT_DISPOSITION, filename),
        ],
        out,
    )
        .into_response())
}

pub async fn feed_status() -> laravel::Result<Json<Value>> {
    let t0 = Instant::now();
    let conn = db::default_connection()?;

    let sql = "SELECT \
            feed_name, active_mode, poll_interval_seconds, \
            to_char(last_attempt_at_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS last_attempt_at_utc, \
            to_char(last_success_at_utc AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS last_success_at_utc, \
            consecutive_failures, last_event_count, last_error, data_age_seconds, is_stale \
         FROM public.v_feed_status \
         ORDER BY updated_at_utc DESC \
         LIMIT 1";

    let maybe_row = conn.query(sql).select_one().await?;
    metrics::record_request("feed_status", 200, t0.elapsed().as_secs_f64());

    match maybe_row {
        Some(r) => Ok(Json(json!({
            "feed_name": r.try_get::<String>("feed_name")?,
            "active_mode": r.try_get::<String>("active_mode")?,
            "poll_interval_seconds": r.try_get::<i32>("poll_interval_seconds")?,
            "last_attempt_at_utc": r.try_get::<Option<String>>("last_attempt_at_utc")?,
            "last_success_at_utc": r.try_get::<Option<String>>("last_success_at_utc")?,
            "consecutive_failures": r.try_get::<i32>("consecutive_failures")?,
            "last_event_count": r.try_get::<Option<i32>>("last_event_count")?,
            "last_error": r.try_get::<Option<String>>("last_error")?,
            "data_age_seconds": r.try_get::<Option<i64>>("data_age_seconds")?,
            "is_stale": r.try_get::<bool>("is_stale")?,
            "disclaimer": "Mode live menampilkan pembaruan berkala dari USGS GeoJSON Feed, bukan pengukuran sensor instan."
        }))),
        None => Ok(Json(json!({
            "feed_name": "usgs_4.5_day",
            "active_mode": "historis",
            "poll_interval_seconds": 60,
            "last_attempt_at_utc": null,
            "last_success_at_utc": null,
            "consecutive_failures": 0,
            "last_event_count": null,
            "last_error": null,
            "data_age_seconds": null,
            "is_stale": true,
            "disclaimer": "Belum ada polling live tercatat; menampilkan arsip historis. Mode live bukan pengukuran sensor instan."
        }))),
    }
}

pub async fn analytics_nearest_islands(
    AxumQuery(q): AxumQuery<NearestIslandsQuery>,
) -> laravel::Result<Json<Value>> {
    let t0 = Instant::now();
    let built = q.filter.build();
    let table = built.namespace.events_current_table();
    let threshold_km = resolve_threshold_km(q.max_distance_km, q.unbounded);
    let conn = db::default_connection()?;

    let mut total_params = built.params.clone();
    let within_expr = if let Some(km) = threshold_km {
        total_params.push(SqlParam::Float(km));
        format!(
            "nearest_island_group IS NOT NULL AND nearest_island_distance_km IS NOT NULL AND nearest_island_distance_km <= ${}",
            total_params.len()
        )
    } else {
        "nearest_island_group IS NOT NULL AND nearest_island_distance_km IS NOT NULL".to_owned()
    };

    let totals_sql = format!(
        "WITH filtered AS ( \
            SELECT region_group, nearest_island_group, nearest_island_distance_km \
            FROM {table} \
            WHERE {} \
         ) \
         SELECT \
            COUNT(*)::bigint AS total_filtered_events, \
            COUNT(*) FILTER (WHERE region_group = 'Lepas pantai')::bigint AS total_offshore_events, \
            COUNT(*) FILTER (WHERE region_group = 'Lepas pantai' AND {within_expr})::bigint AS within_threshold_count, \
            MIN(nearest_island_distance_km) FILTER (WHERE region_group = 'Lepas pantai')::double precision AS offshore_min_km, \
            percentile_cont(0.5) WITHIN GROUP (ORDER BY nearest_island_distance_km) \
                FILTER (WHERE region_group = 'Lepas pantai')::double precision AS offshore_median_km, \
            MAX(nearest_island_distance_km) FILTER (WHERE region_group = 'Lepas pantai')::double precision AS offshore_max_km \
         FROM filtered",
        built.where_sql
    );

    let tr = bind_params(conn.query(db::AssertSqlSafe(totals_sql)), &total_params)
        .select_one()
        .await?
        .ok_or_else(|| laravel::Error::msg("empty nearest-islands aggregate result"))?;

    let total_filtered_events: i64 = tr.try_get("total_filtered_events")?;
    let total_offshore_events: i64 = tr.try_get("total_offshore_events")?;
    let within_threshold_count: i64 = tr.try_get("within_threshold_count")?;
    let beyond_threshold_count: i64 = (total_offshore_events - within_threshold_count).max(0);

    let mut group_params = built.params.clone();
    let group_thresh_clause = if let Some(km) = threshold_km {
        group_params.push(SqlParam::Float(km));
        format!("AND nearest_island_distance_km <= ${}", group_params.len())
    } else {
        String::new()
    };

    let groups_sql = format!(
        "SELECT \
            nearest_island_group, \
            COUNT(*)::bigint AS cnt, \
            MIN(nearest_island_distance_km)::double precision AS min_km, \
            ROUND((percentile_cont(0.5) WITHIN GROUP (ORDER BY nearest_island_distance_km))::numeric, 2)::double precision AS median_km, \
            MAX(nearest_island_distance_km)::double precision AS max_km, \
            MAX(magnitude)::double precision AS max_mag \
         FROM {table} \
         WHERE {} \
           AND region_group = 'Lepas pantai' \
           AND nearest_island_group IS NOT NULL \
           AND nearest_island_distance_km IS NOT NULL \
           {group_thresh_clause} \
         GROUP BY nearest_island_group",
        built.where_sql
    );

    let group_rows = bind_params(conn.query(db::AssertSqlSafe(groups_sql)), &group_params)
        .select()
        .await?;

    struct GroupStats {
        count: i64,
        min_km: Option<f64>,
        median_km: Option<f64>,
        max_km: Option<f64>,
        max_mag: Option<f64>,
    }

    let mut by_island: BTreeMap<String, GroupStats> = BTreeMap::new();
    for r in group_rows {
        let island: String = r.try_get("nearest_island_group")?;
        by_island.insert(
            island,
            GroupStats {
                count: r.try_get("cnt")?,
                min_km: r.try_get("min_km")?,
                median_km: r.try_get("median_km")?,
                max_km: r.try_get("max_km")?,
                max_mag: r.try_get("max_mag")?,
            },
        );
    }

    let pct = |n: i64, denom: i64| -> f64 {
        if denom > 0 {
            ((n as f64) * 10000.0 / (denom as f64)).round() / 100.0
        } else {
            0.0
        }
    };

    let mut ranked: Vec<(&str, GroupStats)> = IDN_MAINLAND_GROUPS
        .iter()
        .map(|&island| {
            let st = by_island.remove(island).unwrap_or(GroupStats {
                count: 0,
                min_km: None,
                median_km: None,
                max_km: None,
                max_mag: None,
            });
            (island, st)
        })
        .collect();
    ranked.sort_by(|a, b| b.1.count.cmp(&a.1.count).then_with(|| a.0.cmp(b.0)));

    let sum_grouped: i64 = ranked.iter().map(|(_, s)| s.count).sum();
    let reconciled = sum_grouped == within_threshold_count
        && (sum_grouped + beyond_threshold_count == total_offshore_events);

    let groups_json: Vec<Value> = ranked
        .into_iter()
        .enumerate()
        .map(|(idx, (island, s))| {
            json!({
                "rank": idx + 1,
                "island_group": island,
                "offshore_near_count": s.count,
                "pct_of_offshore": pct(s.count, total_offshore_events),
                "min_distance_km": s.min_km,
                "median_distance_km": s.median_km,
                "max_distance_km": s.max_km,
                "max_magnitude": s.max_mag
            })
        })
        .collect();

    metrics::record_request("analytics_nearest_islands", 200, t0.elapsed().as_secs_f64());
    Ok(Json(json!({
        "dataset": built.namespace.as_str(),
        "threshold_km": threshold_km,
        "method": "ST_Distance WGS84 geography (GADM v4.1 Indonesia ADM_1)",
        "total_filtered_events": total_filtered_events,
        "total_offshore_events": total_offshore_events,
        "within_threshold_count": within_threshold_count,
        "within_threshold_pct_of_offshore": pct(within_threshold_count, total_offshore_events),
        "beyond_threshold_count": beyond_threshold_count,
        "beyond_threshold_pct_of_offshore": pct(beyond_threshold_count, total_offshore_events),
        "offshore_min_distance_km": tr.try_get::<Option<f64>>("offshore_min_km")?,
        "offshore_median_distance_km": tr.try_get::<Option<f64>>("offshore_median_km")?,
        "offshore_max_distance_km": tr.try_get::<Option<f64>>("offshore_max_km")?,
        "reconciled": reconciled,
        "groups": groups_json,
        "disclaimer": "Analisis kedekatan geodetik hanya berlaku untuk episenter Lepas pantai. Episenter laut tidak pernah diklasifikasikan ulang sebagai gempa daratan."
    })))
}

#[cfg(test)]
mod tests {
    use super::{
        compute_grid_density_stats, escape_csv_cell, resolve_export_format, resolve_threshold_km,
    };

    #[test]
    fn nearest_island_threshold_defaults_and_bounds() {
        assert_eq!(resolve_threshold_km(None, None), Some(100.0));
        assert_eq!(resolve_threshold_km(Some(50.0), None), Some(50.0));
        assert_eq!(resolve_threshold_km(Some(200.0), Some(false)), Some(200.0));
        assert_eq!(resolve_threshold_km(Some(100.0), Some(true)), None);
        assert_eq!(resolve_threshold_km(Some(-10.0), None), Some(100.0));
        assert_eq!(resolve_threshold_km(Some(f64::NAN), None), Some(100.0));
        assert_eq!(resolve_threshold_km(Some(99999.0), None), Some(5000.0));
    }

    #[test]
    fn grid_density_and_sparsity_invariants() {
        let empty = compute_grid_density_stats(2, 240, &[]);
        assert_eq!(empty.occupied_cells, 0);
        assert_eq!(empty.empty_cells, 240);
        assert_eq!(empty.sparsity_pct, 100.0);

        let stats = compute_grid_density_stats(4, 60, &[10, 20, 30, 100]);
        assert_eq!(stats.occupied_cells, 4);
        assert_eq!(stats.empty_cells, 56);
        assert_eq!(stats.total_events, 160);
        assert_eq!(stats.mean_events_per_occupied_cell, 40.0);
        assert_eq!(stats.median_events_per_occupied_cell, 25.0);
        assert_eq!(stats.max_events_in_cell, 100);
        assert!((stats.occupancy_pct + stats.sparsity_pct - 100.0).abs() < 0.02);
    }

    #[test]
    fn export_format_and_csv_escaping_rfc4180() {
        assert_eq!(resolve_export_format(None), "csv");
        assert_eq!(resolve_export_format(Some("CSV")), "csv");
        assert_eq!(resolve_export_format(Some("geojson")), "geojson");
        assert_eq!(resolve_export_format(Some("GEOJSON")), "geojson");
        assert_eq!(resolve_export_format(Some("xml")), "csv");

        assert_eq!(escape_csv_cell("Sumatra"), "Sumatra");
        assert_eq!(escape_csv_cell("12 km E of Bitung, Indonesia"), "\"12 km E of Bitung, Indonesia\"");
        assert_eq!(escape_csv_cell("say \"hi\""), "\"say \"\"hi\"\"\"");
        assert_eq!(escape_csv_cell("line1\nline2"), "\"line1\nline2\"");
    }
}
