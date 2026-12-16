-- Magnitara — Isolated Replay/Synthetic Upsert Function (Tahap 4/5)
-- Menjamin data replay/synthetic hanya masuk ke schema `replay` dan mustahil mencemari `public`.

CREATE OR REPLACE FUNCTION replay.upsert_replay_event_revision(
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
    IF p_mode NOT IN ('replay', 'synthetic') THEN
        RAISE EXCEPTION 'replay.upsert_replay_event_revision rejects non-test mode: %', p_mode;
    END IF;

    INSERT INTO replay.event_revisions (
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

    INSERT INTO replay.events_current (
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
        revision_count         = replay.events_current.revision_count + CASE WHEN v_inserted_rev THEN 1 ELSE 0 END,
        last_updated_local_utc = NOW()
    WHERE (
        EXCLUDED.source_updated_at IS NOT NULL
        AND (
            replay.events_current.source_updated_at IS NULL
            OR EXCLUDED.source_updated_at > replay.events_current.source_updated_at
        )
    );

    IF v_inserted_rev THEN
        RETURN 'inserted_or_updated';
    END IF;
    RETURN 'duplicate_ignored';
END;
$$;
