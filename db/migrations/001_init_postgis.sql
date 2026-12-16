-- Magnitara — PostGIS Schema v1 (Tahap 3)
-- Mendukung konsistensi dual-path (batch & streaming), isolasi mode replay/synthetic,
-- klasifikasi spasial deterministik (GADM v4.1), serta query agregasi langsung berindeks.

CREATE EXTENSION IF NOT EXISTS postgis;

-- ============================================================================
-- 1. Geometri Referensi Berversi (GADM v4.1 Nusantara)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.reference_regions (
    region_code       TEXT PRIMARY KEY,
    country_iso       TEXT NOT NULL,
    region_name       TEXT NOT NULL,
    region_group      TEXT NOT NULL,
    priority          SMALLINT NOT NULL CHECK (priority IN (1, 2)),
    source_layer      TEXT NOT NULL CHECK (source_layer IN ('ADM_0', 'ADM_1')),
    rules_version     TEXT NOT NULL,
    reference_version TEXT NOT NULL,
    geom              GEOMETRY(MultiPolygon, 4326) NOT NULL CHECK (ST_IsValid(geom))
);

CREATE INDEX IF NOT EXISTS idx_reference_regions_geom
    ON public.reference_regions USING GIST (geom);

CREATE INDEX IF NOT EXISTS idx_reference_regions_tiebreak
    ON public.reference_regions (priority ASC, region_code ASC);

-- ============================================================================
-- 2. Katalog Produksi: Riwayat Revisi (Append-Only) & Status Mutakhir
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.event_revisions (
    revision_id       BIGSERIAL PRIMARY KEY,
    -- 12 field kontrak ingest inti
    source            TEXT NOT NULL,
    source_event_id   TEXT NOT NULL,
    event_time_utc    TIMESTAMPTZ NOT NULL,
    source_updated_at TIMESTAMPTZ,
    ingested_at_utc   TIMESTAMPTZ NOT NULL,
    lat               DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN -90.0 AND 90.0),
    lon               DOUBLE PRECISION NOT NULL CHECK (lon BETWEEN -180.0 AND 180.0),
    depth_km          DOUBLE PRECISION,
    magnitude         DOUBLE PRECISION,
    magnitude_type    TEXT,
    source_url        TEXT,
    mode              TEXT NOT NULL CHECK (mode IN ('batch', 'live')),
    -- Dedup, klasifikasi & atribut pendukung
    payload_hash      TEXT NOT NULL,
    mag_band          TEXT NOT NULL,
    depth_band        TEXT NOT NULL,
    is_depth_extreme  BOOLEAN NOT NULL,
    is_active         BOOLEAN NOT NULL DEFAULT TRUE,
    filter_eligible   BOOLEAN NOT NULL DEFAULT TRUE,
    region_group      TEXT NOT NULL,
    region_code       TEXT NOT NULL,
    region_name       TEXT,
    country_iso       TEXT,
    reference_version TEXT NOT NULL,
    rules_version     TEXT NOT NULL,
    source_attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT uq_event_revisions_dedup UNIQUE (source, source_event_id, payload_hash)
);

CREATE INDEX IF NOT EXISTS idx_event_revisions_lookup
    ON public.event_revisions (source, source_event_id, source_updated_at DESC NULLS LAST);

CREATE TABLE IF NOT EXISTS public.events_current (
    -- 12 field kontrak ingest inti
    source            TEXT NOT NULL,
    source_event_id   TEXT NOT NULL,
    event_time_utc    TIMESTAMPTZ NOT NULL,
    source_updated_at TIMESTAMPTZ,
    ingested_at_utc   TIMESTAMPTZ NOT NULL,
    lat               DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN -90.0 AND 90.0),
    lon               DOUBLE PRECISION NOT NULL CHECK (lon BETWEEN -180.0 AND 180.0),
    depth_km          DOUBLE PRECISION,
    magnitude         DOUBLE PRECISION,
    magnitude_type    TEXT,
    source_url        TEXT,
    mode              TEXT NOT NULL CHECK (mode IN ('batch', 'live')),
    -- Klasifikasi & audit
    payload_hash      TEXT NOT NULL,
    mag_band          TEXT NOT NULL,
    depth_band        TEXT NOT NULL,
    is_depth_extreme  BOOLEAN NOT NULL,
    is_active         BOOLEAN NOT NULL DEFAULT TRUE,
    filter_eligible   BOOLEAN NOT NULL DEFAULT TRUE,
    region_group      TEXT NOT NULL,
    region_code       TEXT NOT NULL,
    region_name       TEXT,
    country_iso       TEXT,
    reference_version TEXT NOT NULL,
    rules_version     TEXT NOT NULL,
    source_attributes JSONB NOT NULL DEFAULT '{}'::jsonb,
    geom              GEOMETRY(Point, 4326) NOT NULL,
    revision_count    INTEGER NOT NULL DEFAULT 1,
    first_ingested_at_utc TIMESTAMPTZ NOT NULL,
    last_updated_local_utc TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (source, source_event_id)
);

-- Indeks untuk melayani kueri peta & agregasi analitik langsung <= 1 detik
CREATE INDEX IF NOT EXISTS idx_events_current_geom
    ON public.events_current USING GIST (geom);

CREATE INDEX IF NOT EXISTS idx_events_current_eligible_time
    ON public.events_current (event_time_utc DESC)
    WHERE filter_eligible;

CREATE INDEX IF NOT EXISTS idx_events_current_eligible_region_time
    ON public.events_current (region_group, event_time_utc DESC)
    WHERE filter_eligible;

CREATE INDEX IF NOT EXISTS idx_events_current_eligible_mag_depth
    ON public.events_current (magnitude, depth_km)
    WHERE filter_eligible;

CREATE INDEX IF NOT EXISTS idx_events_current_eligible_bands
    ON public.events_current (region_group, mag_band, depth_band)
    WHERE filter_eligible;

-- ============================================================================
-- 3. Karantina Rekaman Rusak & Status Feed Polling
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.event_quarantine (
    quarantine_id   BIGSERIAL PRIMARY KEY,
    source          TEXT NOT NULL,
    mode            TEXT NOT NULL CHECK (mode IN ('batch', 'live', 'replay', 'synthetic')),
    source_event_id TEXT,
    ingested_at_utc TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reasons         TEXT[] NOT NULL,
    raw_feature     JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS public.feed_poll_state (
    feed_name             TEXT PRIMARY KEY,
    active_mode           TEXT NOT NULL DEFAULT 'live' CHECK (active_mode IN ('live', 'historis', 'replay')),
    poll_interval_seconds INTEGER NOT NULL DEFAULT 60 CHECK (poll_interval_seconds > 0),
    last_attempt_at_utc   TIMESTAMPTZ,
    last_success_at_utc   TIMESTAMPTZ,
    consecutive_failures  INTEGER NOT NULL DEFAULT 0,
    last_event_count      INTEGER,
    last_error            TEXT,
    updated_at_utc        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE OR REPLACE VIEW public.v_feed_status AS
SELECT
    feed_name,
    active_mode,
    poll_interval_seconds,
    last_attempt_at_utc,
    last_success_at_utc,
    consecutive_failures,
    last_event_count,
    last_error,
    updated_at_utc,
    EXTRACT(EPOCH FROM (NOW() - last_success_at_utc))::BIGINT AS data_age_seconds,
    (
        consecutive_failures >= 3
        OR last_success_at_utc IS NULL
        OR (NOW() - last_success_at_utc) > make_interval(secs => poll_interval_seconds * 3)
    ) AS is_stale
FROM public.feed_poll_state;

-- ============================================================================
-- 4. Namespace Terisolasi untuk Pengujian Replay & Sintetis
-- ============================================================================
CREATE SCHEMA IF NOT EXISTS replay;

CREATE TABLE IF NOT EXISTS replay.event_revisions (
    LIKE public.event_revisions INCLUDING DEFAULTS INCLUDING INDEXES
);
ALTER TABLE replay.event_revisions
    DROP CONSTRAINT IF EXISTS event_revisions_mode_check;
ALTER TABLE replay.event_revisions
    DROP CONSTRAINT IF EXISTS replay_event_revisions_mode_check;
ALTER TABLE replay.event_revisions
    ADD CONSTRAINT replay_event_revisions_mode_check CHECK (mode IN ('replay', 'synthetic'));
ALTER TABLE replay.event_revisions
    DROP CONSTRAINT IF EXISTS uq_replay_event_revisions_dedup;
ALTER TABLE replay.event_revisions
    ADD CONSTRAINT uq_replay_event_revisions_dedup UNIQUE (source, source_event_id, payload_hash);

CREATE TABLE IF NOT EXISTS replay.events_current (
    LIKE public.events_current INCLUDING DEFAULTS INCLUDING CONSTRAINTS INCLUDING INDEXES
);
ALTER TABLE replay.events_current
    DROP CONSTRAINT IF EXISTS events_current_mode_check;
ALTER TABLE replay.events_current
    DROP CONSTRAINT IF EXISTS replay_events_current_mode_check;
ALTER TABLE replay.events_current
    ADD CONSTRAINT replay_events_current_mode_check CHECK (mode IN ('replay', 'synthetic'));

-- ============================================================================
-- 5. Fungsi Klasifikasi Spasial & Upsert Deterministik (Dual-Path Parity)
-- ============================================================================
CREATE OR REPLACE FUNCTION public.classify_point_region(
    p_lat DOUBLE PRECISION,
    p_lon DOUBLE PRECISION
) RETURNS TABLE (
    region_group TEXT,
    region_code  TEXT,
    region_name  TEXT,
    country_iso  TEXT
)
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_pt GEOMETRY(Point, 4326);
BEGIN
    IF p_lat IS NULL OR p_lon IS NULL OR p_lat < -12.0 OR p_lat > 8.0 OR p_lon < 94.0 OR p_lon > 142.0 THEN
        RETURN QUERY SELECT 'Tidak terpetakan'::TEXT, 'OUT_OF_BBOX'::TEXT, NULL::TEXT, NULL::TEXT;
        RETURN;
    END IF;

    v_pt := ST_SetSRID(ST_MakePoint(p_lon, p_lat), 4326);

    RETURN QUERY
    SELECT r.region_group, r.region_code, r.region_name, r.country_iso
    FROM public.reference_regions r
    WHERE r.geom && v_pt
      AND ST_Covers(r.geom, v_pt)
    ORDER BY r.priority ASC, r.region_code ASC
    LIMIT 1;

    IF NOT FOUND THEN
        RETURN QUERY SELECT 'Lepas pantai'::TEXT, 'OFFSHORE'::TEXT, 'Lepas pantai'::TEXT, NULL::TEXT;
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION public.upsert_event_revision(
    p_source            TEXT,
    p_source_event_id   TEXT,
    p_event_time_utc    TIMESTAMPTZ,
    p_source_updated_at TIMESTAMPTZ,
    p_ingested_at_utc   TIMESTAMPTZ,
    p_lat               DOUBLE PRECISION,
    p_lon               DOUBLE PRECISION,
    p_depth_km          DOUBLE PRECISION,
    p_magnitude         DOUBLE PRECISION,
    p_magnitude_type    TEXT,
    p_source_url        TEXT,
    p_mode              TEXT,
    p_payload_hash      TEXT,
    p_mag_band          TEXT,
    p_depth_band        TEXT,
    p_is_depth_extreme  BOOLEAN,
    p_is_active         BOOLEAN,
    p_filter_eligible   BOOLEAN,
    p_region_group      TEXT,
    p_region_code       TEXT,
    p_region_name       TEXT,
    p_country_iso       TEXT,
    p_reference_version TEXT,
    p_rules_version     TEXT,
    p_source_attributes JSONB
) RETURNS TEXT
LANGUAGE plpgsql AS $$
DECLARE
    v_inserted_rev BOOLEAN := FALSE;
    v_rev_id BIGINT;
BEGIN
    INSERT INTO public.event_revisions (
        source, source_event_id, event_time_utc, source_updated_at, ingested_at_utc,
        lat, lon, depth_km, magnitude, magnitude_type, source_url, mode,
        payload_hash, mag_band, depth_band, is_depth_extreme, is_active, filter_eligible,
        region_group, region_code, region_name, country_iso,
        reference_version, rules_version, source_attributes
    ) VALUES (
        p_source, p_source_event_id, p_event_time_utc, p_source_updated_at, p_ingested_at_utc,
        p_lat, p_lon, p_depth_km, p_magnitude, p_magnitude_type, p_source_url, p_mode,
        p_payload_hash, p_mag_band, p_depth_band, p_is_depth_extreme, p_is_active, p_filter_eligible,
        p_region_group, p_region_code, p_region_name, p_country_iso,
        p_reference_version, p_rules_version, COALESCE(p_source_attributes, '{}'::jsonb)
    )
    ON CONFLICT (source, source_event_id, payload_hash) DO NOTHING
    RETURNING revision_id INTO v_rev_id;

    v_inserted_rev := (v_rev_id IS NOT NULL);

    INSERT INTO public.events_current (
        source, source_event_id, event_time_utc, source_updated_at, ingested_at_utc,
        lat, lon, depth_km, magnitude, magnitude_type, source_url, mode,
        payload_hash, mag_band, depth_band, is_depth_extreme, is_active, filter_eligible,
        region_group, region_code, region_name, country_iso,
        reference_version, rules_version, source_attributes,
        geom, revision_count, first_ingested_at_utc, last_updated_local_utc
    ) VALUES (
        p_source, p_source_event_id, p_event_time_utc, p_source_updated_at, p_ingested_at_utc,
        p_lat, p_lon, p_depth_km, p_magnitude, p_magnitude_type, p_source_url, p_mode,
        p_payload_hash, p_mag_band, p_depth_band, p_is_depth_extreme, p_is_active, p_filter_eligible,
        p_region_group, p_region_code, p_region_name, p_country_iso,
        p_reference_version, p_rules_version, COALESCE(p_source_attributes, '{}'::jsonb),
        ST_SetSRID(ST_MakePoint(p_lon, p_lat), 4326),
        1, p_ingested_at_utc, NOW()
    )
    ON CONFLICT (source, source_event_id) DO UPDATE SET
        event_time_utc         = EXCLUDED.event_time_utc,
        source_updated_at      = EXCLUDED.source_updated_at,
        ingested_at_utc        = EXCLUDED.ingested_at_utc,
        lat                    = EXCLUDED.lat,
        lon                    = EXCLUDED.lon,
        depth_km               = EXCLUDED.depth_km,
        magnitude              = EXCLUDED.magnitude,
        magnitude_type         = EXCLUDED.magnitude_type,
        source_url             = EXCLUDED.source_url,
        mode                   = EXCLUDED.mode,
        payload_hash           = EXCLUDED.payload_hash,
        mag_band               = EXCLUDED.mag_band,
        depth_band             = EXCLUDED.depth_band,
        is_depth_extreme       = EXCLUDED.is_depth_extreme,
        is_active              = EXCLUDED.is_active,
        filter_eligible        = EXCLUDED.filter_eligible,
        region_group           = EXCLUDED.region_group,
        region_code            = EXCLUDED.region_code,
        region_name            = EXCLUDED.region_name,
        country_iso            = EXCLUDED.country_iso,
        reference_version      = EXCLUDED.reference_version,
        rules_version          = EXCLUDED.rules_version,
        source_attributes      = EXCLUDED.source_attributes,
        geom                   = EXCLUDED.geom,
        revision_count         = public.events_current.revision_count + CASE WHEN v_inserted_rev THEN 1 ELSE 0 END,
        last_updated_local_utc = NOW()
    WHERE (
        -- Revisi terbaru berdasarkan source_updated_at menang; revisi terlambat tidak pernah menimpa
        EXCLUDED.source_updated_at IS NOT NULL
        AND (
            public.events_current.source_updated_at IS NULL
            OR EXCLUDED.source_updated_at > public.events_current.source_updated_at
        )
    );

    IF v_inserted_rev THEN
        RETURN 'inserted_or_updated';
    END IF;
    RETURN 'duplicate_ignored';
END;
$$;
