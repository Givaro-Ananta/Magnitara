-- Magnitara: Tabel Eksperimen Klaster Spasial-Temporal ST-DBSCAN (PRD §3.3)
-- Disimpan terpisah dari tabel P0 events_current agar klasifikasi daratan deterministik
-- tidak pernah tercampur atau termutasi oleh eksperimen eksploratif.
-- Isolasi penuh antara namespace produksi (public.*) dan simulasi uji (replay.*).

CREATE TABLE IF NOT EXISTS public.st_dbscan_runs (
    profile_key       TEXT PRIMARY KEY,
    label             TEXT NOT NULL,
    description       TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    eps_km            DOUBLE PRECISION NOT NULL CHECK (eps_km > 0),
    eps_days          DOUBLE PRECISION NOT NULL CHECK (eps_days > 0),
    min_samples       INTEGER NOT NULL CHECK (min_samples >= 2),
    total_events      INTEGER NOT NULL CHECK (total_events >= 0),
    clustered_events  INTEGER NOT NULL CHECK (clustered_events >= 0),
    noise_events      INTEGER NOT NULL CHECK (noise_events >= 0),
    cluster_count     INTEGER NOT NULL CHECK (cluster_count >= 0),
    computed_at_utc   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_public_st_dbscan_conservation
        CHECK (clustered_events + noise_events = total_events)
);

CREATE TABLE IF NOT EXISTS public.st_dbscan_clusters (
    profile_key             TEXT NOT NULL REFERENCES public.st_dbscan_runs(profile_key) ON DELETE CASCADE,
    cluster_id              INTEGER NOT NULL CHECK (cluster_id >= 1),
    event_count             INTEGER NOT NULL CHECK (event_count >= 2),
    core_count              INTEGER NOT NULL CHECK (core_count >= 1),
    border_count            INTEGER NOT NULL CHECK (border_count >= 0),
    start_time_utc          TIMESTAMPTZ NOT NULL,
    end_time_utc            TIMESTAMPTZ NOT NULL,
    duration_days           DOUBLE PRECISION NOT NULL CHECK (duration_days >= 0),
    centroid_lat            DOUBLE PRECISION NOT NULL,
    centroid_lon            DOUBLE PRECISION NOT NULL,
    radius_km               DOUBLE PRECISION NOT NULL CHECK (radius_km >= 0),
    max_magnitude           DOUBLE PRECISION,
    median_magnitude        DOUBLE PRECISION,
    median_depth_km         DOUBLE PRECISION,
    peak_source             TEXT NOT NULL,
    peak_event_id           TEXT NOT NULL,
    peak_event_time_utc     TIMESTAMPTZ NOT NULL,
    peak_place              TEXT,
    dominant_region_group   TEXT NOT NULL,
    dominant_nearest_island TEXT,
    offshore_ratio          DOUBLE PRECISION NOT NULL CHECK (offshore_ratio >= 0 AND offshore_ratio <= 100),
    hull_geom               GEOMETRY(Geometry, 4326),
    PRIMARY KEY (profile_key, cluster_id)
);

CREATE TABLE IF NOT EXISTS public.st_dbscan_members (
    profile_key     TEXT NOT NULL,
    source          TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    cluster_id      INTEGER NOT NULL,
    is_core         BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (profile_key, source, source_event_id),
    FOREIGN KEY (profile_key, cluster_id)
        REFERENCES public.st_dbscan_clusters(profile_key, cluster_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_public_st_dbscan_clusters_rank
    ON public.st_dbscan_clusters (profile_key, event_count DESC, max_magnitude DESC);

CREATE INDEX IF NOT EXISTS idx_public_st_dbscan_members_cluster
    ON public.st_dbscan_members (profile_key, cluster_id);

-- ============================================================================
-- Namespace Replay Terisolasi (replay.st_dbscan_*)
-- ============================================================================
CREATE TABLE IF NOT EXISTS replay.st_dbscan_runs (
    profile_key       TEXT PRIMARY KEY,
    label             TEXT NOT NULL,
    description       TEXT NOT NULL,
    algorithm_version TEXT NOT NULL,
    eps_km            DOUBLE PRECISION NOT NULL CHECK (eps_km > 0),
    eps_days          DOUBLE PRECISION NOT NULL CHECK (eps_days > 0),
    min_samples       INTEGER NOT NULL CHECK (min_samples >= 2),
    total_events      INTEGER NOT NULL CHECK (total_events >= 0),
    clustered_events  INTEGER NOT NULL CHECK (clustered_events >= 0),
    noise_events      INTEGER NOT NULL CHECK (noise_events >= 0),
    cluster_count     INTEGER NOT NULL CHECK (cluster_count >= 0),
    computed_at_utc   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_replay_st_dbscan_conservation
        CHECK (clustered_events + noise_events = total_events)
);

CREATE TABLE IF NOT EXISTS replay.st_dbscan_clusters (
    profile_key             TEXT NOT NULL REFERENCES replay.st_dbscan_runs(profile_key) ON DELETE CASCADE,
    cluster_id              INTEGER NOT NULL CHECK (cluster_id >= 1),
    event_count             INTEGER NOT NULL CHECK (event_count >= 2),
    core_count              INTEGER NOT NULL CHECK (core_count >= 1),
    border_count            INTEGER NOT NULL CHECK (border_count >= 0),
    start_time_utc          TIMESTAMPTZ NOT NULL,
    end_time_utc            TIMESTAMPTZ NOT NULL,
    duration_days           DOUBLE PRECISION NOT NULL CHECK (duration_days >= 0),
    centroid_lat            DOUBLE PRECISION NOT NULL,
    centroid_lon            DOUBLE PRECISION NOT NULL,
    radius_km               DOUBLE PRECISION NOT NULL CHECK (radius_km >= 0),
    max_magnitude           DOUBLE PRECISION,
    median_magnitude        DOUBLE PRECISION,
    median_depth_km         DOUBLE PRECISION,
    peak_source             TEXT NOT NULL,
    peak_event_id           TEXT NOT NULL,
    peak_event_time_utc     TIMESTAMPTZ NOT NULL,
    peak_place              TEXT,
    dominant_region_group   TEXT NOT NULL,
    dominant_nearest_island TEXT,
    offshore_ratio          DOUBLE PRECISION NOT NULL CHECK (offshore_ratio >= 0 AND offshore_ratio <= 100),
    hull_geom               GEOMETRY(Geometry, 4326),
    PRIMARY KEY (profile_key, cluster_id)
);

CREATE TABLE IF NOT EXISTS replay.st_dbscan_members (
    profile_key     TEXT NOT NULL,
    source          TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    cluster_id      INTEGER NOT NULL,
    is_core         BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (profile_key, source, source_event_id),
    FOREIGN KEY (profile_key, cluster_id)
        REFERENCES replay.st_dbscan_clusters(profile_key, cluster_id)
        ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_replay_st_dbscan_clusters_rank
    ON replay.st_dbscan_clusters (profile_key, event_count DESC, max_magnitude DESC);

CREATE INDEX IF NOT EXISTS idx_replay_st_dbscan_members_cluster
    ON replay.st_dbscan_members (profile_key, cluster_id);
