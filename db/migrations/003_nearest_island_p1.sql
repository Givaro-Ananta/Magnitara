-- Magnitara: Analisis Pulau Terdekat untuk Episenter Lepas Pantai (P1 PRD v2)
-- Hanya berlaku untuk episenter dengan region_group = 'Lepas pantai'.
-- Tidak pernah mengubah klasifikasi daratan P0 maupun melabeli gempa laut sebagai gempa daratan.
-- Jarak dihitung menggunakan metrik geodetik WGS84 (ST_Distance pada PostGIS geography)
-- terhadap poligon referensi beku GADM v4.1 daratan Indonesia (country_iso = 'IDN').

-- ============================================================================
-- 1. Subdivisi Lossless Poligon Daratan Indonesia untuk KNN Geodetik Cepat
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.reference_idn_subdivided (
    sub_id       BIGSERIAL PRIMARY KEY,
    region_code  TEXT NOT NULL,
    region_name  TEXT NOT NULL,
    region_group TEXT NOT NULL,
    geog         GEOGRAPHY(Geometry, 4326) NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reference_idn_subdivided_geog
    ON public.reference_idn_subdivided USING GIST (geog);

CREATE OR REPLACE FUNCTION public.refresh_reference_idn_subdivided()
RETURNS INTEGER
LANGUAGE plpgsql AS $$
DECLARE
    v_count INTEGER := 0;
BEGIN
    TRUNCATE TABLE public.reference_idn_subdivided RESTART IDENTITY;

    INSERT INTO public.reference_idn_subdivided (region_code, region_name, region_group, geog)
    SELECT
        r.region_code,
        r.region_name,
        r.region_group,
        ST_Subdivide(r.geom, 256)::geography
    FROM public.reference_regions r
    WHERE r.country_iso = 'IDN';

    GET DIAGNOSTICS v_count = ROW_COUNT;
    ANALYZE public.reference_idn_subdivided;
    RETURN v_count;
END;
$$;

-- ============================================================================
-- 2. Fungsi Deterministik Pencari Pulau Indonesia Terdekat (Geodetik WGS84)
-- ============================================================================
CREATE OR REPLACE FUNCTION public.find_nearest_indonesia_island(
    p_lat DOUBLE PRECISION,
    p_lon DOUBLE PRECISION
) RETURNS TABLE (
    nearest_island_group       TEXT,
    nearest_island_name        TEXT,
    nearest_island_distance_km DOUBLE PRECISION
)
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_geog GEOGRAPHY;
BEGIN
    IF p_lat IS NULL OR p_lon IS NULL OR p_lat < -90.0 OR p_lat > 90.0 OR p_lon < -180.0 OR p_lon > 180.0 THEN
        RETURN;
    END IF;

    v_geog := ST_SetSRID(ST_MakePoint(p_lon, p_lat), 4326)::geography;

    IF EXISTS (SELECT 1 FROM public.reference_idn_subdivided LIMIT 1) THEN
        RETURN QUERY
        WITH knn AS (
            SELECT
                s.region_code,
                s.region_group,
                s.region_name,
                ST_Distance(s.geog, v_geog) / 1000.0 AS dist_km
            FROM public.reference_idn_subdivided s
            ORDER BY s.geog <-> v_geog
            LIMIT 24
        )
        SELECT
            k.region_group,
            k.region_name,
            ROUND(k.dist_km::numeric, 2)::DOUBLE PRECISION
        FROM knn k
        ORDER BY k.dist_km ASC, k.region_code ASC
        LIMIT 1;
    ELSE
        RETURN QUERY
        SELECT
            r.region_group,
            r.region_name,
            ROUND((ST_Distance(r.geom::geography, v_geog) / 1000.0)::numeric, 2)::DOUBLE PRECISION AS dist_km
        FROM public.reference_regions r
        WHERE r.country_iso = 'IDN'
        ORDER BY ST_Distance(r.geom::geography, v_geog) ASC, r.region_code ASC
        LIMIT 1;
    END IF;
END;
$$;

-- ============================================================================
-- 3. Kolom Terpisah P1 pada public.events_current & replay.events_current
-- ============================================================================
ALTER TABLE public.events_current
    ADD COLUMN IF NOT EXISTS nearest_island_group TEXT,
    ADD COLUMN IF NOT EXISTS nearest_island_name TEXT,
    ADD COLUMN IF NOT EXISTS nearest_island_distance_km DOUBLE PRECISION;

ALTER TABLE replay.events_current
    ADD COLUMN IF NOT EXISTS nearest_island_group TEXT,
    ADD COLUMN IF NOT EXISTS nearest_island_name TEXT,
    ADD COLUMN IF NOT EXISTS nearest_island_distance_km DOUBLE PRECISION;

CREATE INDEX IF NOT EXISTS idx_events_current_offshore_nearest
    ON public.events_current (nearest_island_group, nearest_island_distance_km)
    WHERE filter_eligible AND region_group = 'Lepas pantai';

CREATE INDEX IF NOT EXISTS idx_replay_events_current_offshore_nearest
    ON replay.events_current (nearest_island_group, nearest_island_distance_km)
    WHERE filter_eligible AND region_group = 'Lepas pantai';

-- ============================================================================
-- 4. Trigger Paritas Dual-Path (Batch, Streaming Live, dan Replay)
-- ============================================================================
CREATE OR REPLACE FUNCTION public.trg_populate_nearest_island()
RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    v_rec RECORD;
BEGIN
    IF NEW.region_group = 'Lepas pantai' THEN
        SELECT
            f.nearest_island_group,
            f.nearest_island_name,
            f.nearest_island_distance_km
        INTO v_rec
        FROM public.find_nearest_indonesia_island(NEW.lat, NEW.lon) f;

        NEW.nearest_island_group       := v_rec.nearest_island_group;
        NEW.nearest_island_name        := v_rec.nearest_island_name;
        NEW.nearest_island_distance_km := v_rec.nearest_island_distance_km;
    ELSE
        NEW.nearest_island_group       := NULL;
        NEW.nearest_island_name        := NULL;
        NEW.nearest_island_distance_km := NULL;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_public_events_current_nearest_island ON public.events_current;
CREATE TRIGGER trg_public_events_current_nearest_island
    BEFORE INSERT OR UPDATE OF lat, lon, region_group
    ON public.events_current
    FOR EACH ROW
    EXECUTE FUNCTION public.trg_populate_nearest_island();

DROP TRIGGER IF EXISTS trg_replay_events_current_nearest_island ON replay.events_current;
CREATE TRIGGER trg_replay_events_current_nearest_island
    BEFORE INSERT OR UPDATE OF lat, lon, region_group
    ON replay.events_current
    FOR EACH ROW
    EXECUTE FUNCTION public.trg_populate_nearest_island();

-- ============================================================================
-- 5. Refresh Subdivisi & Backfill Idempoten untuk Data yang Sudah Ada
-- ============================================================================
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.reference_idn_subdivided LIMIT 1)
       AND EXISTS (SELECT 1 FROM public.reference_regions WHERE country_iso = 'IDN' LIMIT 1) THEN
        PERFORM public.refresh_reference_idn_subdivided();
    END IF;
END $$;

UPDATE public.events_current e
SET
    nearest_island_group       = f.nearest_island_group,
    nearest_island_name        = f.nearest_island_name,
    nearest_island_distance_km = f.nearest_island_distance_km
FROM (
    SELECT
        src.source,
        src.source_event_id,
        fn.nearest_island_group,
        fn.nearest_island_name,
        fn.nearest_island_distance_km
    FROM public.events_current src
    CROSS JOIN LATERAL public.find_nearest_indonesia_island(src.lat, src.lon) fn
    WHERE src.region_group = 'Lepas pantai'
      AND src.nearest_island_group IS NULL
) f
WHERE e.source = f.source
  AND e.source_event_id = f.source_event_id;

UPDATE public.events_current
SET
    nearest_island_group       = NULL,
    nearest_island_name        = NULL,
    nearest_island_distance_km = NULL
WHERE region_group <> 'Lepas pantai'
  AND (nearest_island_group IS NOT NULL OR nearest_island_distance_km IS NOT NULL);

UPDATE replay.events_current e
SET
    nearest_island_group       = f.nearest_island_group,
    nearest_island_name        = f.nearest_island_name,
    nearest_island_distance_km = f.nearest_island_distance_km
FROM (
    SELECT
        src.source,
        src.source_event_id,
        fn.nearest_island_group,
        fn.nearest_island_name,
        fn.nearest_island_distance_km
    FROM replay.events_current src
    CROSS JOIN LATERAL public.find_nearest_indonesia_island(src.lat, src.lon) fn
    WHERE src.region_group = 'Lepas pantai'
      AND src.nearest_island_group IS NULL
) f
WHERE e.source = f.source
  AND e.source_event_id = f.source_event_id;

UPDATE replay.events_current
SET
    nearest_island_group       = NULL,
    nearest_island_name        = NULL,
    nearest_island_distance_km = NULL
WHERE region_group <> 'Lepas pantai'
  AND (nearest_island_group IS NOT NULL OR nearest_island_distance_km IS NOT NULL);
