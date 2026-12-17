//! Magnitara Read-Only API powered by Laravel for Rust (`laravel-rust = "=0.3.0"`).

pub mod filters;
pub mod handlers;
pub mod metrics;

use laravel::prelude::*;

fn api_routes(route: &mut Router) {
    route.prefix("/v1").group(|v1| {
        v1.get("/events", handlers::list_events);
        v1.get("/events/{source}/{source_event_id}", handlers::show_event);
        v1.get("/analytics/summary", handlers::analytics_summary);
        v1.get("/analytics/regions", handlers::analytics_regions);
        v1.get("/analytics/nearest-islands", handlers::analytics_nearest_islands);
        v1.get("/analytics/clusters", handlers::analytics_clusters);
        v1.get("/analytics/distributions", handlers::analytics_distributions);
        v1.get("/analytics/trends", handlers::analytics_trends);
        v1.get("/analytics/grid", handlers::analytics_grid);
        v1.get("/feed-status", handlers::feed_status);
    });
}

fn ops_routes(route: &mut Router) {
    route.get("/health", handlers::health);
    route.get("/metrics", handlers::prometheus_metrics);
}

fn trusted_hosts() -> Vec<String> {
    std::env::var("TRUSTED_HOSTS")
        .unwrap_or_else(|_| "localhost,127.0.0.1,api,magnitara-api".to_owned())
        .split(',')
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToOwned::to_owned)
        .collect()
}

pub fn build_app() -> Application {
    Application::configure()
        .with_middleware(|middleware, _| {
            middleware.trust_hosts(trusted_hosts());
        })
        .with_routing(|routing, _| {
            routing.routes(ops_routes);
            routing.api(api_routes);
        })
        .create()
}

pub fn run_app() -> std::process::ExitCode {
    Application::configure()
        .with_middleware(|middleware, _| {
            middleware.trust_hosts(trusted_hosts());
        })
        .with_routing(|routing, _| {
            routing.routes(ops_routes);
            routing.api(api_routes);
        })
        .run()
}

#[cfg(test)]
mod tests {
    use super::build_app;
    use laravel::testing::prelude::*;

    #[laravel::test(app = build_app)]
    async fn metrics_endpoint_exposes_prometheus_text(app: Application) {
        let resp = app.get("/metrics").await;
        resp.assert_ok();
        resp.assert_see("magnitara_api_uptime_seconds");
    }

    #[laravel::test(app = build_app)]
    async fn unknown_api_route_returns_json_404(app: Application) {
        app.get("/api/v1/nonexistent").await.assert_not_found();
    }
}
