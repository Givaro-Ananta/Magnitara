//! Shared query filter parsing and parameterized SQL clause construction.
//! Ensures Monitoring and Analytics endpoints always apply identical filter semantics
//! and strictly isolate production (`public`) from test (`replay`) namespaces.

use laravel::db;
use serde::Deserialize;

#[derive(Debug, Clone, Default, Deserialize)]
pub struct SharedFilterParams {
    pub start: Option<String>,
    pub end: Option<String>,
    pub region: Option<String>,
    pub min_mag: Option<f64>,
    pub max_mag: Option<f64>,
    pub min_depth: Option<f64>,
    pub max_depth: Option<f64>,
    pub mag_band: Option<String>,
    pub depth_band: Option<String>,
    pub dataset: Option<String>,
}

#[derive(Debug, Clone)]
pub enum SqlParam {
    Text(String),
    Float(f64),
    Int(i64),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DatasetNamespace {
    Production,
    Replay,
}

impl DatasetNamespace {
    pub fn from_opt(raw: Option<&str>) -> Self {
        match raw.map(str::trim) {
            Some("replay") => Self::Replay,
            _ => Self::Production,
        }
    }

    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Production => "production",
            Self::Replay => "replay",
        }
    }

    pub const fn events_current_table(self) -> &'static str {
        match self {
            Self::Production => "public.events_current",
            Self::Replay => "replay.events_current",
        }
    }

    pub const fn event_revisions_table(self) -> &'static str {
        match self {
            Self::Production => "public.event_revisions",
            Self::Replay => "replay.event_revisions",
        }
    }

    pub const fn st_dbscan_runs_table(self) -> &'static str {
        match self {
            Self::Production => "public.st_dbscan_runs",
            Self::Replay => "replay.st_dbscan_runs",
        }
    }

    pub const fn st_dbscan_clusters_table(self) -> &'static str {
        match self {
            Self::Production => "public.st_dbscan_clusters",
            Self::Replay => "replay.st_dbscan_clusters",
        }
    }

    pub const fn st_dbscan_members_table(self) -> &'static str {
        match self {
            Self::Production => "public.st_dbscan_members",
            Self::Replay => "replay.st_dbscan_members",
        }
    }
}

pub struct BuiltFilter {
    pub namespace: DatasetNamespace,
    pub where_sql: String,
    pub params: Vec<SqlParam>,
}

fn non_empty(opt: &Option<String>) -> Option<&str> {
    opt.as_deref().map(str::trim).filter(|s| !s.is_empty())
}

impl SharedFilterParams {
    pub fn build(&self) -> BuiltFilter {
        let namespace = DatasetNamespace::from_opt(self.dataset.as_deref());
        let mut clauses: Vec<String> = vec!["filter_eligible = TRUE".to_owned()];
        let mut params: Vec<SqlParam> = Vec::new();

        if let Some(start) = non_empty(&self.start) {
            params.push(SqlParam::Text(start.to_owned()));
            clauses.push(format!("event_time_utc >= ${}::text::timestamptz", params.len()));
        }
        if let Some(end) = non_empty(&self.end) {
            params.push(SqlParam::Text(end.to_owned()));
            clauses.push(format!("event_time_utc <= ${}::text::timestamptz", params.len()));
        }
        if let Some(region_raw) = non_empty(&self.region) {
            let regions: Vec<&str> = region_raw
                .split(',')
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .collect();
            if !regions.is_empty() {
                let mut placeholders = Vec::with_capacity(regions.len());
                for r in regions {
                    params.push(SqlParam::Text(r.to_owned()));
                    placeholders.push(format!("${}", params.len()));
                }
                clauses.push(format!("region_group IN ({})", placeholders.join(", ")));
            }
        }
        if let Some(v) = self.min_mag.filter(|v| v.is_finite()) {
            params.push(SqlParam::Float(v));
            clauses.push(format!("magnitude >= ${}", params.len()));
        }
        if let Some(v) = self.max_mag.filter(|v| v.is_finite()) {
            params.push(SqlParam::Float(v));
            clauses.push(format!("magnitude <= ${}", params.len()));
        }
        if let Some(v) = self.min_depth.filter(|v| v.is_finite()) {
            params.push(SqlParam::Float(v));
            clauses.push(format!("depth_km >= ${}", params.len()));
        }
        if let Some(v) = self.max_depth.filter(|v| v.is_finite()) {
            params.push(SqlParam::Float(v));
            clauses.push(format!("depth_km <= ${}", params.len()));
        }
        if let Some(mb_raw) = non_empty(&self.mag_band) {
            let bands: Vec<&str> = mb_raw
                .split(',')
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .collect();
            if !bands.is_empty() {
                let mut placeholders = Vec::with_capacity(bands.len());
                for b in bands {
                    params.push(SqlParam::Text(b.to_owned()));
                    placeholders.push(format!("${}", params.len()));
                }
                clauses.push(format!("mag_band IN ({})", placeholders.join(", ")));
            }
        }
        if let Some(db_raw) = non_empty(&self.depth_band) {
            let bands: Vec<&str> = db_raw
                .split(',')
                .map(str::trim)
                .filter(|s| !s.is_empty())
                .collect();
            if !bands.is_empty() {
                let mut placeholders = Vec::with_capacity(bands.len());
                for b in bands {
                    params.push(SqlParam::Text(b.to_owned()));
                    placeholders.push(format!("${}", params.len()));
                }
                clauses.push(format!("depth_band IN ({})", placeholders.join(", ")));
            }
        }

        BuiltFilter {
            namespace,
            where_sql: clauses.join(" AND "),
            params,
        }
    }
}

pub fn bind_params<'c>(mut query: db::Query<'c>, params: &[SqlParam]) -> db::Query<'c> {
    for p in params {
        query = match p {
            SqlParam::Text(v) => query.bind(v.clone()),
            SqlParam::Float(v) => query.bind(*v),
            SqlParam::Int(v) => query.bind(*v),
        };
    }
    query
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_namespace_is_strictly_production() {
        let f = SharedFilterParams::default().build();
        assert_eq!(f.namespace, DatasetNamespace::Production);
        assert_eq!(f.namespace.events_current_table(), "public.events_current");
        assert_eq!(f.where_sql, "filter_eligible = TRUE");
        assert!(f.params.is_empty());
    }

    #[test]
    fn replay_namespace_isolates_to_replay_schema() {
        let f = SharedFilterParams {
            dataset: Some("replay".into()),
            ..Default::default()
        }
        .build();
        assert_eq!(f.namespace, DatasetNamespace::Replay);
        assert_eq!(f.namespace.events_current_table(), "replay.events_current");
        assert_eq!(f.namespace.event_revisions_table(), "replay.event_revisions");
    }

    #[test]
    fn unknown_dataset_falls_back_safely_to_production() {
        let f = SharedFilterParams {
            dataset: Some("public; DROP TABLE events_current;".into()),
            ..Default::default()
        }
        .build();
        assert_eq!(f.namespace, DatasetNamespace::Production);
        assert_eq!(f.namespace.events_current_table(), "public.events_current");
    }

    #[test]
    fn parameterized_filters_number_placeholders_deterministically() {
        let f = SharedFilterParams {
            start: Some("2024-01-01T00:00:00Z".into()),
            end: Some("2024-12-31T23:59:59Z".into()),
            region: Some("Papua, Sulawesi".into()),
            min_mag: Some(5.0),
            max_depth: Some(70.0),
            ..Default::default()
        }
        .build();
        assert_eq!(f.params.len(), 6);
        assert!(f.where_sql.contains("event_time_utc >= $1::text::timestamptz"));
        assert!(f.where_sql.contains("event_time_utc <= $2::text::timestamptz"));
        assert!(f.where_sql.contains("region_group IN ($3, $4)"));
        assert!(f.where_sql.contains("magnitude >= $5"));
        assert!(f.where_sql.contains("depth_km <= $6"));
    }
}
