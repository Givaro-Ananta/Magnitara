import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import {
  EventGeoJsonFeature,
  EventsGeoJsonResponse,
  GridResponse,
  MAG_BAND_OPTIONS,
  MapLayerMode,
  RegionsResponse,
} from "../types";
import {
  depthBandLabel,
  fmtCoords,
  fmtDepth,
  fmtInt,
  fmtMag,
  fmtPct,
  fmtPlaceId,
  fmtRegionNameId,
  fmtUtc,
} from "../utils/format";

export interface SeismicMapProps {
  geojson: EventsGeoJsonResponse | null;
  regionsData: RegionsResponse | null;
  gridData: GridResponse | null;
  gridStep: 2 | 4;
  onGridStepChange: (step: 2 | 4) => void;
  layerMode: MapLayerMode;
  onLayerModeChange: (mode: MapLayerMode) => void;
  selectedEvent: { source: string; id: string; lon?: number; lat?: number } | null;
  onSelectEvent: (source: string, id: string, lon?: number, lat?: number) => void;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

interface EventBrief {
  source: string;
  id: string;
  magnitude: number | null;
  magnitudeType: string | null;
  magBand: string;
  depthKm: number | null;
  depthBand: string;
  isDepthExtreme: boolean;
  eventTimeUtc: string;
  regionGroup: string;
  regionName: string | null;
  place: string | null;
  lon: number;
  lat: number;
}

interface RegionCountItem {
  name: string;
  count: number;
}

type MapPreviewData =
  | {
      kind: "cluster";
      clusterId: number;
      coords: [number, number];
      count: number;
      maxMag: number | null;
      avgMag: number | null;
      m6PlusCount: number;
      minDepthKm: number | null;
      maxDepthKm: number | null;
      medianDepthKm: number | null;
      shallowCount: number;
      midCount: number;
      deepCount: number;
      strongest: EventBrief | null;
      latest: { magnitude: number | null; eventTimeUtc: string; place: string | null } | null;
      topRegions: RegionCountItem[];
      leavesLoaded: boolean;
    }
  | {
      kind: "event";
      coords: [number, number];
      event: EventBrief;
    }
  | {
      kind: "region";
      coords: [number, number];
      regionGroup: string;
      isIndonesia: boolean;
      count: number;
      pctCatalog: number | null;
      pctMainland: number | null;
      maxMag: number | null;
      medianDepthKm: number | null;
      strongest: EventBrief | null;
      latestTimeUtc: string | null;
    }
  | {
      kind: "grid";
      coords: [number, number];
      stepDeg: number;
      minLon: number;
      maxLon: number;
      minLat: number;
      maxLat: number;
      count: number;
      maxMag: number | null;
      medianDepthKm: number | null;
      strongest: EventBrief | null;
    };

interface MapPreviewState {
  data: MapPreviewData;
  pinned: boolean;
}

const EMPTY_FC: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
const DEFAULT_MAP_CENTER: [number, number] = [118.0, -2.0];
const DEFAULT_MAP_ZOOM = 4.0;

function isViewShifted(map: maplibregl.Map): boolean {
  const c = map.getCenter();
  return (
    Math.abs(map.getZoom() - DEFAULT_MAP_ZOOM) > 0.15 ||
    Math.abs(c.lng - DEFAULT_MAP_CENTER[0]) > 0.8 ||
    Math.abs(c.lat - DEFAULT_MAP_CENTER[1]) > 0.8
  );
}

class RecenterMapControl implements maplibregl.IControl {
  private container: HTMLDivElement | null = null;
  private button: HTMLButtonElement | null = null;
  private onRecenter: () => void;

  constructor(onRecenter: () => void) {
    this.onRecenter = onRecenter;
  }

  onAdd(): HTMLElement {
    const container = document.createElement("div");
    container.className = "maplibregl-ctrl maplibregl-ctrl-group";

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "map-recenter-btn";
    btn.setAttribute("aria-label", "Tengahkan ulang peta ke Nusantara");
    btn.title = "Tengahkan ulang peta";
    btn.innerHTML =
      '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
      '<circle cx="12" cy="12" r="5" />' +
      '<circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" />' +
      '<line x1="12" y1="2.5" x2="12" y2="5.5" />' +
      '<line x1="12" y1="18.5" x2="12" y2="21.5" />' +
      '<line x1="2.5" y1="12" x2="5.5" y2="12" />' +
      '<line x1="18.5" y1="12" x2="21.5" y2="12" />' +
      "</svg>";
    btn.addEventListener("click", () => this.onRecenter());

    container.appendChild(btn);
    this.container = container;
    this.button = btn;
    return container;
  }

  onRemove(): void {
    this.container?.remove();
    this.container = null;
    this.button = null;
  }

  setMoved(moved: boolean): void {
    if (!this.button) return;
    this.button.classList.toggle("is-moved", moved);
  }
}

function buildGraticule(): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = [];
  for (let lon = 94; lon <= 142; lon += 4) {
    features.push({
      type: "Feature",
      properties: {},
      geometry: { type: "LineString", coordinates: [[lon, -12], [lon, 8]] },
    });
  }
  for (let lat = -12; lat <= 8; lat += 4) {
    features.push({
      type: "Feature",
      properties: {},
      geometry: { type: "LineString", coordinates: [[94, lat], [142, lat]] },
    });
  }
  return { type: "FeatureCollection", features };
}

const CATALOG_BBOX_FC: GeoJSON.FeatureCollection = {
  type: "FeatureCollection",
  features: [
    {
      type: "Feature",
      properties: {},
      geometry: {
        type: "Polygon",
        coordinates: [[[94, -12], [142, -12], [142, 8], [94, 8], [94, -12]]],
      },
    },
  ],
};

function magColor(mag: number | null | undefined, band?: string): string {
  if (band === ">=7.0" || (mag !== null && mag !== undefined && mag >= 7.0)) return "#6E1B3A";
  if (band === "6.0-<7.0" || (mag !== null && mag !== undefined && mag >= 6.0)) return "#C8432F";
  if (band === "5.0-<6.0" || (mag !== null && mag !== undefined && mag >= 5.0)) return "#E8833A";
  return "#F2C14E";
}

function toNumberOrNull(v: unknown): number | null {
  if (v === null || v === undefined || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function medianOf(values: number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

function featureToBrief(feat: GeoJSON.Feature): EventBrief | null {
  const props = feat.properties as Record<string, unknown> | null;
  if (!props || feat.geometry?.type !== "Point") return null;
  const coords = feat.geometry.coordinates;
  return {
    source: String(props.source ?? ""),
    id: String(props.source_event_id ?? ""),
    magnitude: toNumberOrNull(props.magnitude),
    magnitudeType: props.magnitude_type ? String(props.magnitude_type) : null,
    magBand: String(props.mag_band ?? "4.5-<5.0"),
    depthKm: toNumberOrNull(props.depth_km),
    depthBand: String(props.depth_band ?? "tidak_diketahui"),
    isDepthExtreme: Boolean(props.is_depth_extreme),
    eventTimeUtc: String(props.event_time_utc ?? ""),
    regionGroup: String(props.region_group ?? "Tidak terpetakan"),
    regionName: props.region_name ? String(props.region_name) : null,
    place: props.place ? String(props.place) : null,
    lon: Number(coords[0]),
    lat: Number(coords[1]),
  };
}

function summarizeEvents(features: GeoJSON.Feature[]): {
  strongest: EventBrief | null;
  latest: { magnitude: number | null; eventTimeUtc: string; place: string | null } | null;
  medianDepthKm: number | null;
  topRegions: RegionCountItem[];
} {
  let strongest: EventBrief | null = null;
  let latest: { magnitude: number | null; eventTimeUtc: string; place: string | null } | null = null;
  const depths: number[] = [];
  const regionCounts = new Map<string, number>();

  for (const feat of features) {
    const brief = featureToBrief(feat);
    if (!brief) continue;

    if (brief.depthKm !== null) depths.push(brief.depthKm);
    regionCounts.set(brief.regionGroup, (regionCounts.get(brief.regionGroup) ?? 0) + 1);

    if (
      !strongest ||
      (brief.magnitude ?? -1) > (strongest.magnitude ?? -1) ||
      ((brief.magnitude ?? -1) === (strongest.magnitude ?? -1) &&
        brief.eventTimeUtc > strongest.eventTimeUtc)
    ) {
      strongest = brief;
    }

    if (!latest || brief.eventTimeUtc > latest.eventTimeUtc) {
      latest = {
        magnitude: brief.magnitude,
        eventTimeUtc: brief.eventTimeUtc,
        place: brief.place,
      };
    }
  }

  const topRegions = Array.from(regionCounts.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 3)
    .map(([name, count]) => ({ name, count }));

  return {
    strongest,
    latest,
    medianDepthKm: medianOf(depths),
    topRegions,
  };
}

export const SeismicMap: React.FC<SeismicMapProps> = ({
  geojson,
  regionsData,
  gridData,
  gridStep,
  onGridStepChange,
  layerMode,
  onLayerModeChange,
  selectedEvent,
  onSelectEvent,
  loading,
  error,
  onRetry,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const cardRef = useRef<HTMLDivElement | null>(null);
  const previewCloseBtnRef = useRef<HTMLButtonElement | null>(null);
  const [mapReady, setMapReady] = useState(false);
  const [regionsGeo, setRegionsGeo] = useState<GeoJSON.FeatureCollection | null>(null);
  const [preview, setPreview] = useState<MapPreviewState | null>(null);
  const [cardPos, setCardPos] = useState<{ left: number; top: number } | null>(null);

  const previewRef = useRef<MapPreviewState | null>(null);
  const clusterReqSeqRef = useRef(0);
  const geojsonRef = useRef<EventsGeoJsonResponse | null>(geojson);
  const regionsDataRef = useRef<RegionsResponse | null>(regionsData);
  const gridStepRef = useRef<2 | 4>(gridStep);
  const layerModeRef = useRef<MapLayerMode>(layerMode);
  const onSelectEventRef = useRef(onSelectEvent);

  useEffect(() => {
    previewRef.current = preview;
  }, [preview]);

  useEffect(() => {
    geojsonRef.current = geojson;
  }, [geojson]);

  useEffect(() => {
    regionsDataRef.current = regionsData;
  }, [regionsData]);

  useEffect(() => {
    gridStepRef.current = gridStep;
  }, [gridStep]);

  useEffect(() => {
    layerModeRef.current = layerMode;
  }, [layerMode]);

  useEffect(() => {
    onSelectEventRef.current = onSelectEvent;
  }, [onSelectEvent]);

  const regionFeatureStats = useMemo(() => {
    const byRegion = new Map<string, EventGeoJsonFeature[]>();
    for (const f of geojson?.features ?? []) {
      const key = f.properties.region_group;
      const arr = byRegion.get(key);
      if (arr) arr.push(f);
      else byRegion.set(key, [f]);
    }
    const out = new Map<
      string,
      { strongest: EventBrief | null; latestTimeUtc: string | null; medianDepthKm: number | null }
    >();
    for (const [key, list] of byRegion.entries()) {
      const summary = summarizeEvents(list as unknown as GeoJSON.Feature[]);
      out.set(key, {
        strongest: summary.strongest,
        latestTimeUtc: summary.latest?.eventTimeUtc ?? null,
        medianDepthKm: summary.medianDepthKm,
      });
    }
    return out;
  }, [geojson]);

  const regionStatsRef = useRef(regionFeatureStats);
  useEffect(() => {
    regionStatsRef.current = regionFeatureStats;
  }, [regionFeatureStats]);

  const computeCardPos = useCallback((coords: [number, number]) => {
    const map = mapRef.current;
    const container = containerRef.current;
    if (!map || !container) return;

    const pt = map.project(coords);
    const canvasW = container.clientWidth;
    const canvasH = container.clientHeight;
    const cardW = cardRef.current?.offsetWidth || 312;
    const cardH = cardRef.current?.offsetHeight || 256;
    const pad = 12;
    const zoomReserveRight = 54;

    let left = pt.x + 18;
    if (left + cardW > canvasW - zoomReserveRight) {
      left = pt.x - cardW - 18;
    }
    left = Math.max(pad, Math.min(left, canvasW - cardW - pad));

    let top = pt.y - cardH / 2;
    top = Math.max(pad, Math.min(top, canvasH - cardH - pad));

    setCardPos({ left: Math.round(left), top: Math.round(top) });
  }, []);

  useLayoutEffect(() => {
    if (!preview) {
      setCardPos(null);
      return;
    }
    computeCardPos(preview.data.coords);
  }, [preview, computeCardPos]);

  useEffect(() => {
    setPreview(null);
  }, [geojson, layerMode]);

  const closePreview = useCallback(() => {
    setPreview(null);
    containerRef.current?.focus({ preventScroll: true });
  }, []);

  useEffect(() => {
    if (!preview?.pinned) return;
    previewCloseBtnRef.current?.focus({ preventScroll: true });
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        closePreview();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [preview?.pinned, preview?.data.kind, closePreview]);

  useEffect(() => {
    let active = true;
    fetch("/geo/nusantara_regions_simplified.geojson")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (active && data) setRegionsGeo(data);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    // Self-contained vector basemap from Public Domain Natural Earth 1:10m avoids third-party tile API keys.
    const map = new maplibregl.Map({
      container: containerRef.current,
      style: {
        version: 8,
        glyphs: "https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf",
        sources: {
          graticule: {
            type: "geojson",
            data: buildGraticule(),
          },
          "catalog-bbox": {
            type: "geojson",
            data: CATALOG_BBOX_FC,
          },
        },
        layers: [
          {
            id: "bg-ocean",
            type: "background",
            paint: { "background-color": "#DCE2DF" },
          },
          {
            id: "graticule-lines",
            type: "line",
            source: "graticule",
            paint: {
              "line-color": "#C5CEC9",
              "line-width": 0.75,
            },
          },
          {
            id: "catalog-bbox-outline",
            type: "line",
            source: "catalog-bbox",
            paint: {
              "line-color": "#6E5D4F",
              "line-width": 1,
              "line-dasharray": [4, 3],
            },
          },
        ],
      },
      center: DEFAULT_MAP_CENTER,
      zoom: DEFAULT_MAP_ZOOM,
      minZoom: 3.0,
      maxZoom: 12.0,
    });

    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");

    const recenterCtrl = new RecenterMapControl(() => {
      setPreview(null);
      const reducedMotion =
        typeof window !== "undefined" &&
        window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      map.easeTo({
        center: DEFAULT_MAP_CENTER,
        zoom: DEFAULT_MAP_ZOOM,
        bearing: 0,
        pitch: 0,
        duration: reducedMotion ? 0 : 450,
      });
    });
    map.addControl(recenterCtrl, "top-right");

    const syncRecenterState = () => {
      recenterCtrl.setMoved(isViewShifted(map));
    };
    map.on("moveend", syncRecenterState);
    map.on("zoomend", syncRecenterState);

    const openClusterPreview = (feat: maplibregl.MapGeoJSONFeature, pinned: boolean) => {
      const props = (feat.properties || {}) as Record<string, unknown>;
      const clusterId = Number(props.cluster_id);
      const count = Number(props.point_count ?? 0);
      if (!Number.isFinite(clusterId) || feat.geometry.type !== "Point") return;

      const coords = feat.geometry.coordinates as [number, number];
      const maxMagRaw = toNumberOrNull(props.max_mag);
      const sumMag = toNumberOrNull(props.sum_mag) ?? 0;
      const magCount = toNumberOrNull(props.mag_count) ?? 0;
      const minDepthRaw = toNumberOrNull(props.min_depth);
      const maxDepthRaw = toNumberOrNull(props.max_depth);

      const baseData: MapPreviewData = {
        kind: "cluster",
        clusterId,
        coords,
        count,
        maxMag: maxMagRaw !== null && maxMagRaw > 0 ? maxMagRaw : null,
        avgMag: magCount > 0 ? sumMag / magCount : null,
        m6PlusCount: Number(props.m6_plus ?? 0),
        minDepthKm: minDepthRaw !== null && minDepthRaw < 99990 ? minDepthRaw : null,
        maxDepthKm: maxDepthRaw !== null && maxDepthRaw >= 0 ? maxDepthRaw : null,
        medianDepthKm: null,
        shallowCount: Number(props.shallow_count ?? 0),
        midCount: Number(props.mid_count ?? 0),
        deepCount: Number(props.deep_count ?? 0),
        strongest: null,
        latest: null,
        topRegions: [],
        leavesLoaded: false,
      };

      setPreview({ data: baseData, pinned });

      const reqSeq = ++clusterReqSeqRef.current;
      const src = map.getSource("earthquakes") as maplibregl.GeoJSONSource | undefined;
      if (!src) return;

      src
        .getClusterLeaves(clusterId, Math.min(Math.max(count, 1), 12000), 0)
        .then((leaves) => {
          if (reqSeq !== clusterReqSeqRef.current) return;
          const summary = summarizeEvents(leaves);
          setPreview((prev) => {
            if (!prev || prev.data.kind !== "cluster" || prev.data.clusterId !== clusterId) {
              return prev;
            }
            return {
              ...prev,
              data: {
                ...prev.data,
                strongest: summary.strongest,
                latest: summary.latest,
                medianDepthKm: summary.medianDepthKm,
                topRegions: summary.topRegions,
                leavesLoaded: true,
              },
            };
          });
        })
        .catch(() => undefined);
    };

    const openEventPreview = (feat: maplibregl.MapGeoJSONFeature, pinned: boolean) => {
      const brief = featureToBrief(feat);
      if (!brief) return;
      clusterReqSeqRef.current++;
      setPreview({
        data: {
          kind: "event",
          coords: [brief.lon, brief.lat],
          event: brief,
        },
        pinned,
      });
    };

    const openRegionPreview = (
      feat: maplibregl.MapGeoJSONFeature,
      lngLat: maplibregl.LngLat,
      pinned: boolean
    ) => {
      const props = (feat.properties || {}) as Record<string, unknown>;
      const regionGroup = String(props.region_group ?? "");
      if (!regionGroup) return;
      clusterReqSeqRef.current++;

      const isIndonesia = props.is_indonesia !== false;
      const rData = regionsDataRef.current;
      const catRow = rData?.categories.find((c) => c.region_group === regionGroup);
      const idnRow = rData?.indonesia_mainland.ranking.find((r) => r.region_group === regionGroup);
      const stats = regionStatsRef.current.get(regionGroup);

      setPreview({
        data: {
          kind: "region",
          coords: [lngLat.lng, lngLat.lat],
          regionGroup,
          isIndonesia,
          count: catRow?.count ?? Number(props.event_count ?? 0),
          pctCatalog: catRow?.proportion_pct ?? null,
          pctMainland: idnRow?.pct_of_idn_mainland ?? null,
          maxMag: stats?.strongest?.magnitude ?? null,
          medianDepthKm: stats?.medianDepthKm ?? null,
          strongest: stats?.strongest ?? null,
          latestTimeUtc: stats?.latestTimeUtc ?? null,
        },
        pinned,
      });
    };

    const openGridPreview = (
      feat: maplibregl.MapGeoJSONFeature,
      lngLat: maplibregl.LngLat,
      pinned: boolean
    ) => {
      const props = (feat.properties || {}) as Record<string, unknown>;
      const minLon = Number(props.min_lon);
      const maxLon = Number(props.max_lon);
      const minLat = Number(props.min_lat);
      const maxLat = Number(props.max_lat);
      const count = Number(props.count ?? 0);
      if (!Number.isFinite(minLon) || !Number.isFinite(maxLon)) return;
      clusterReqSeqRef.current++;

      const matching = (geojsonRef.current?.features ?? []).filter((f) => {
        const [lon, lat] = f.geometry.coordinates;
        return lon >= minLon && lon <= maxLon && lat >= minLat && lat <= maxLat;
      });
      const summary = summarizeEvents(matching as unknown as GeoJSON.Feature[]);

      setPreview({
        data: {
          kind: "grid",
          coords: [lngLat.lng, lngLat.lat],
          stepDeg: gridStepRef.current,
          minLon,
          maxLon,
          minLat,
          maxLat,
          count,
          maxMag: summary.strongest?.magnitude ?? null,
          medianDepthKm: summary.medianDepthKm,
          strongest: summary.strongest,
        },
        pinned,
      });
    };

    map.on("load", () => {
      map.addSource("nusantara-regions", {
        type: "geojson",
        data: EMPTY_FC,
      });

      map.addLayer({
        id: "regions-base-fill",
        type: "fill",
        source: "nusantara-regions",
        paint: {
          "fill-color": [
            "case",
            ["==", ["get", "is_indonesia"], false],
            "#EDE7DF",
            "#FAF7F2",
          ],
          "fill-opacity": 1,
        },
      });

      map.addLayer({
        id: "regions-choropleth-fill",
        type: "fill",
        source: "nusantara-regions",
        layout: { visibility: "none" },
        paint: {
          "fill-color": [
            "case",
            ["==", ["get", "is_indonesia"], false],
            "#E2D9CE",
            [
              "interpolate",
              ["linear"],
              ["coalesce", ["get", "event_count"], 0],
              0,
              "#F3EAE1",
              25,
              "#DEC4AC",
              100,
              "#C1956E",
              300,
              "#9B673F",
              600,
              "#7A4B2A",
            ],
          ],
          "fill-opacity": 0.9,
        },
      });

      map.addLayer({
        id: "regions-outline",
        type: "line",
        source: "nusantara-regions",
        paint: {
          "line-color": "#6E5D4F",
          "line-width": 0.85,
        },
      });

      map.addSource("historical-grid", {
        type: "geojson",
        data: EMPTY_FC,
      });

      map.addLayer({
        id: "grid-fill",
        type: "fill",
        source: "historical-grid",
        layout: { visibility: "none" },
        paint: {
          "fill-color": [
            "interpolate",
            ["linear"],
            ["coalesce", ["get", "count"], 0],
            1,
            "#EFE2D5",
            20,
            "#D2AC88",
            100,
            "#A87248",
            400,
            "#7A4B2A",
          ],
          "fill-opacity": 0.78,
        },
      });

      map.addLayer({
        id: "grid-outline",
        type: "line",
        source: "historical-grid",
        layout: { visibility: "none" },
        paint: {
          "line-color": "#261C15",
          "line-width": 0.6,
          "line-opacity": 0.4,
        },
      });

      // Cluster circles stay neutral --primary so they are not confused with magnitude bands.
      map.addSource("earthquakes", {
        type: "geojson",
        data: EMPTY_FC,
        cluster: true,
        clusterMaxZoom: 7,
        clusterRadius: 42,
        clusterProperties: {
          max_mag: ["max", ["coalesce", ["get", "magnitude"], 0]],
          sum_mag: ["+", ["coalesce", ["get", "magnitude"], 0]],
          mag_count: ["+", ["case", ["!=", ["get", "magnitude"], null], 1, 0]],
          m6_plus: ["+", ["case", [">=", ["coalesce", ["get", "magnitude"], 0], 6.0], 1, 0]],
          min_depth: ["min", ["coalesce", ["get", "depth_km"], 99999]],
          max_depth: ["max", ["coalesce", ["get", "depth_km"], -1]],
          shallow_count: ["+", ["case", ["==", ["get", "depth_band"], "dangkal"], 1, 0]],
          mid_count: ["+", ["case", ["==", ["get", "depth_band"], "menengah"], 1, 0]],
          deep_count: ["+", ["case", ["==", ["get", "depth_band"], "dalam"], 1, 0]],
        },
      });

      map.addLayer({
        id: "clusters",
        type: "circle",
        source: "earthquakes",
        filter: ["has", "point_count"],
        paint: {
          "circle-color": "#7A4B2A",
          "circle-stroke-color": "#FFFFFF",
          "circle-stroke-width": 1.5,
          "circle-radius": [
            "step",
            ["get", "point_count"],
            14,
            25,
            18,
            150,
            23,
            600,
            28,
          ],
        },
      });

      map.addLayer({
        id: "cluster-count",
        type: "symbol",
        source: "earthquakes",
        filter: ["has", "point_count"],
        layout: {
          "text-field": ["get", "point_count_abbreviated"],
          "text-font": ["Open Sans Semibold"],
          "text-size": 12,
        },
        paint: {
          "text-color": "#FFFFFF",
        },
      });

      map.addLayer({
        id: "unclustered-point",
        type: "circle",
        source: "earthquakes",
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-color": [
            "match",
            ["get", "mag_band"],
            "4.5-<5.0",
            "#F2C14E",
            "5.0-<6.0",
            "#E8833A",
            "6.0-<7.0",
            "#C8432F",
            ">=7.0",
            "#6E1B3A",
            "#F2C14E",
          ],
          "circle-radius": [
            "match",
            ["get", "mag_band"],
            "4.5-<5.0",
            4,
            "5.0-<6.0",
            6,
            "6.0-<7.0",
            9,
            ">=7.0",
            13,
            4,
          ],
          "circle-stroke-color": "#261C15",
          "circle-stroke-width": 1,
        },
      });

      map.addSource("preview-anchor", {
        type: "geojson",
        data: EMPTY_FC,
      });

      map.addLayer({
        id: "preview-ring",
        type: "circle",
        source: "preview-anchor",
        paint: {
          "circle-radius": ["coalesce", ["get", "ring_radius"], 18],
          "circle-color": "rgba(122, 75, 42, 0.14)",
          "circle-stroke-color": "#261C15",
          "circle-stroke-width": 2.2,
        },
      });

      map.addSource("selected-event", {
        type: "geojson",
        data: EMPTY_FC,
      });

      map.addLayer({
        id: "selected-ring",
        type: "circle",
        source: "selected-event",
        paint: {
          "circle-radius": [
            "match",
            ["get", "mag_band"],
            "4.5-<5.0",
            12,
            "5.0-<6.0",
            14,
            "6.0-<7.0",
            17,
            ">=7.0",
            21,
            15,
          ],
          "circle-color": "rgba(122, 75, 42, 0.18)",
          "circle-stroke-color": "#261C15",
          "circle-stroke-width": 2.5,
        },
      });

      map.addLayer({
        id: "selected-dot",
        type: "circle",
        source: "selected-event",
        paint: {
          "circle-color": [
            "match",
            ["get", "mag_band"],
            "4.5-<5.0",
            "#F2C14E",
            "5.0-<6.0",
            "#E8833A",
            "6.0-<7.0",
            "#C8432F",
            ">=7.0",
            "#6E1B3A",
            "#7A4B2A",
          ],
          "circle-radius": [
            "match",
            ["get", "mag_band"],
            "4.5-<5.0",
            5,
            "5.0-<6.0",
            7,
            "6.0-<7.0",
            10,
            ">=7.0",
            13,
            7,
          ],
          "circle-stroke-color": "#FFFFFF",
          "circle-stroke-width": 2,
        },
      });

      map.on("click", "clusters", (e) => {
        const feats = map.queryRenderedFeatures(e.point, { layers: ["clusters"] });
        if (!feats.length) return;
        openClusterPreview(feats[0], true);
      });

      map.on("mousemove", "clusters", (e) => {
        if (previewRef.current?.pinned) return;
        const feat = e.features?.[0];
        if (!feat) return;
        const cid = Number(feat.properties?.cluster_id);
        if (
          previewRef.current?.data.kind === "cluster" &&
          previewRef.current.data.clusterId === cid
        ) {
          return;
        }
        openClusterPreview(feat, false);
      });

      map.on("click", "unclustered-point", (e) => {
        const feat = e.features?.[0];
        if (!feat) return;
        openEventPreview(feat, true);
      });

      map.on("mousemove", "unclustered-point", (e) => {
        if (previewRef.current?.pinned) return;
        const feat = e.features?.[0];
        if (!feat) return;
        const eid = String(feat.properties?.source_event_id ?? "");
        if (previewRef.current?.data.kind === "event" && previewRef.current.data.event.id === eid) {
          return;
        }
        openEventPreview(feat, false);
      });

      map.on("click", "regions-choropleth-fill", (e) => {
        const feat = e.features?.[0];
        if (!feat) return;
        openRegionPreview(feat, e.lngLat, true);
      });

      map.on("mousemove", "regions-choropleth-fill", (e) => {
        if (previewRef.current?.pinned) return;
        const feat = e.features?.[0];
        if (!feat) return;
        openRegionPreview(feat, e.lngLat, false);
      });

      map.on("click", "grid-fill", (e) => {
        const feat = e.features?.[0];
        if (!feat) return;
        openGridPreview(feat, e.lngLat, true);
      });

      map.on("mousemove", "grid-fill", (e) => {
        if (previewRef.current?.pinned) return;
        const feat = e.features?.[0];
        if (!feat) return;
        openGridPreview(feat, e.lngLat, false);
      });

      const interactiveLayers = [
        "clusters",
        "unclustered-point",
        "regions-choropleth-fill",
        "grid-fill",
      ];
      for (const layerId of interactiveLayers) {
        map.on("mouseenter", layerId, () => {
          map.getCanvas().style.cursor = "pointer";
        });
        map.on("mouseleave", layerId, () => {
          map.getCanvas().style.cursor = "";
          if (!previewRef.current?.pinned) {
            clusterReqSeqRef.current++;
            setPreview(null);
          }
        });
      }

      map.on("click", (e) => {
        const activeLayers =
          layerModeRef.current === "epicenter"
            ? ["clusters", "unclustered-point"]
            : layerModeRef.current === "region"
              ? ["regions-choropleth-fill"]
              : ["grid-fill"];
        const hit = map.queryRenderedFeatures(e.point, { layers: activeLayers });
        if (hit.length === 0 && previewRef.current) {
          setPreview(null);
        }
      });

      const syncAnchorOnMove = () => {
        const current = previewRef.current;
        if (!current) return;
        computeCardPos(current.data.coords);
      };
      map.on("move", syncAnchorOnMove);
      map.on("resize", syncAnchorOnMove);

      setMapReady(true);
    });

    mapRef.current = map;
    return () => {
      map.remove();
      mapRef.current = null;
      setMapReady(false);
    };
  }, [computeCardPos]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("earthquakes") as maplibregl.GeoJSONSource | undefined;
    if (src) {
      src.setData((geojson as unknown as GeoJSON.FeatureCollection) || EMPTY_FC);
    }
  }, [geojson, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady || !regionsGeo) return;
    const countMap = new Map<string, number>();
    for (const row of regionsData?.categories || []) {
      countMap.set(row.region_group, row.count);
    }
    const enriched: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: regionsGeo.features.map((f) => ({
        ...f,
        properties: {
          ...f.properties,
          event_count: countMap.get(String(f.properties?.region_group || "")) ?? 0,
        },
      })),
    };
    const src = map.getSource("nusantara-regions") as maplibregl.GeoJSONSource | undefined;
    if (src) src.setData(enriched);
  }, [regionsGeo, regionsData, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("historical-grid") as maplibregl.GeoJSONSource | undefined;
    if (!src) return;
    if (!gridData) {
      src.setData(EMPTY_FC);
      return;
    }
    const fc: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: gridData.cells.map((c) => ({
        type: "Feature",
        properties: {
          count: c.count,
          min_lon: c.min_lon,
          max_lon: c.max_lon,
          min_lat: c.min_lat,
          max_lat: c.max_lat,
        },
        geometry: {
          type: "Polygon",
          coordinates: [
            [
              [c.min_lon, c.min_lat],
              [c.max_lon, c.min_lat],
              [c.max_lon, c.max_lat],
              [c.min_lon, c.max_lat],
              [c.min_lon, c.min_lat],
            ],
          ],
        },
      })),
    };
    src.setData(fc);
  }, [gridData, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const setVis = (id: string, visible: boolean) => {
      if (map.getLayer(id)) {
        map.setLayoutProperty(id, "visibility", visible ? "visible" : "none");
      }
    };
    setVis("clusters", layerMode === "epicenter");
    setVis("cluster-count", layerMode === "epicenter");
    setVis("unclustered-point", layerMode === "epicenter");
    setVis("regions-choropleth-fill", layerMode === "region");
    setVis("grid-fill", layerMode === "grid");
    setVis("grid-outline", layerMode === "grid");
  }, [layerMode, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("preview-anchor") as maplibregl.GeoJSONSource | undefined;
    if (!src) return;
    if (preview?.pinned && (preview.data.kind === "cluster" || preview.data.kind === "event")) {
      const radius =
        preview.data.kind === "cluster"
          ? preview.data.count >= 600
            ? 34
            : preview.data.count >= 150
              ? 29
              : preview.data.count >= 25
                ? 24
                : 20
          : 15;
      src.setData({
        type: "FeatureCollection",
        features: [
          {
            type: "Feature",
            properties: { ring_radius: radius },
            geometry: { type: "Point", coordinates: preview.data.coords },
          },
        ],
      });
    } else {
      src.setData(EMPTY_FC);
    }
  }, [preview, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const src = map.getSource("selected-event") as maplibregl.GeoJSONSource | undefined;
    if (!src) return;
    if (selectedEvent && selectedEvent.lon !== undefined && selectedEvent.lat !== undefined) {
      const matched = geojsonRef.current?.features.find(
        (f) =>
          f.properties.source_event_id === selectedEvent.id &&
          f.properties.source === selectedEvent.source
      );
      const exactCoords: [number, number] = matched
        ? [matched.geometry.coordinates[0], matched.geometry.coordinates[1]]
        : [selectedEvent.lon, selectedEvent.lat];
      const magBand = matched?.properties.mag_band ?? "5.0-<6.0";

      src.setData({
        type: "FeatureCollection",
        features: [
          {
            type: "Feature",
            properties: { mag_band: magBand },
            geometry: { type: "Point", coordinates: exactCoords },
          },
        ],
      });
      // Zoom past clusterMaxZoom (7) so the exact epicenter dot unclusters cleanly inside the ring.
      map.easeTo({
        center: exactCoords,
        zoom: Math.max(map.getZoom(), 8.2),
      });
    } else {
      src.setData(EMPTY_FC);
    }
  }, [selectedEvent, mapReady]);

  const handleZoomCluster = useCallback((clusterId: number, coords: [number, number]) => {
    const map = mapRef.current;
    if (!map) return;
    const src = map.getSource("earthquakes") as maplibregl.GeoJSONSource | undefined;
    if (!src) return;
    src
      .getClusterExpansionZoom(clusterId)
      .then((zoom) => {
        setPreview(null);
        map.easeTo({ center: coords, zoom });
      })
      .catch(() => undefined);
  }, []);

  const handleOpenEventDetail = useCallback((brief: EventBrief) => {
    setPreview(null);
    onSelectEventRef.current(brief.source, brief.id, brief.lon, brief.lat);
  }, []);

  return (
    <section className="panel col-8 data-panel" aria-label="Peta episenter gempa">
      <div className="map-toolbar">
        <div>
          <h2 className="panel-title">Peta Sebaran Episenter</h2>
          <span className="panel-sub">
            {geojson
              ? `${fmtInt(geojson.count)} kejadian pada jendela aktif · arahkan kursor atau klik lingkaran untuk pratinjau`
              : loading
                ? "Memuat titik peta..."
                : ""}
          </span>
        </div>

        <div className="btn-group" role="group" aria-label="Pilih lapisan peta">
          {(
            [
              { value: "epicenter", label: "Episenter" },
              { value: "region", label: "Wilayah" },
              { value: "grid", label: "Grid historis" },
            ] as const
          ).map((opt) => (
            <button
              key={opt.value}
              type="button"
              className={`btn btn-chip${layerMode === opt.value ? " is-selected" : ""}`}
              aria-pressed={layerMode === opt.value}
              onClick={() => onLayerModeChange(opt.value)}
            >
              {opt.label}
            </button>
          ))}

          {layerMode === "grid" && (
            <>
              <button
                type="button"
                className={`btn btn-chip${gridStep === 2 ? " is-selected" : ""}`}
                aria-pressed={gridStep === 2}
                onClick={() => onGridStepChange(2)}
              >
                2°
              </button>
              <button
                type="button"
                className={`btn btn-chip${gridStep === 4 ? " is-selected" : ""}`}
                aria-pressed={gridStep === 4}
                onClick={() => onGridStepChange(4)}
              >
                4°
              </button>
            </>
          )}
        </div>
      </div>

      {error ? (
        <div className="state-box is-error" role="alert">
          <strong>Gagal memuat data peta.</strong>
          <span>{error}</span>
          <button type="button" className="btn" onClick={onRetry}>
            Coba lagi
          </button>
        </div>
      ) : (
        <div className="map-stage">
          <div
            ref={containerRef}
            className="map-canvas"
            tabIndex={-1}
            aria-label="Peta interaktif MapLibre"
          />

          {preview && (
            <div
              ref={cardRef}
              className={`map-preview-card${preview.pinned ? " is-pinned" : " is-hover"}`}
              role={preview.pinned ? "dialog" : "status"}
              aria-label="Pratinjau area gempa"
              style={cardPos ? { left: `${cardPos.left}px`, top: `${cardPos.top}px` } : undefined}
            >
              {preview.data.kind === "cluster" && (
                <>
                  <div className="map-preview-head">
                    <div>
                      <div className="map-preview-eyebrow">
                        {preview.pinned ? "Cluster Episenter (Disematkan)" : "Pratinjau Cluster"}
                      </div>
                      <div className="map-preview-title">
                        {fmtInt(preview.data.count)} gempa tercatat
                      </div>
                    </div>
                    {preview.pinned && (
                      <button
                        ref={previewCloseBtnRef}
                        type="button"
                        className="btn map-preview-close"
                        onClick={closePreview}
                        aria-label="Tutup pratinjau"
                      >
                        Tutup
                      </button>
                    )}
                  </div>

                  <div className="map-preview-metrics">
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Terkuat di area</span>
                      <span className="map-preview-val">
                        <span
                          className="map-preview-dot"
                          style={{ background: magColor(preview.data.maxMag) }}
                          aria-hidden="true"
                        />
                        {preview.data.maxMag !== null
                          ? `M ${fmtMag(preview.data.maxMag)}`
                          : "Tidak tersedia"}
                      </span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Rata-rata / M &gt;= 6,0</span>
                      <span className="map-preview-val">
                        {preview.data.avgMag !== null
                          ? `M ${fmtMag(preview.data.avgMag)}`
                          : "Tidak tersedia"}{" "}
                        · {fmtInt(preview.data.m6PlusCount)}
                      </span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Rentang kedalaman</span>
                      <span className="map-preview-val">
                        {preview.data.minDepthKm !== null && preview.data.maxDepthKm !== null
                          ? `${fmtMag(preview.data.minDepthKm)} - ${fmtDepth(preview.data.maxDepthKm)}`
                          : "Tidak tersedia"}
                      </span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Kedalaman median</span>
                      <span className="map-preview-val">
                        {preview.data.leavesLoaded
                          ? fmtDepth(preview.data.medianDepthKm)
                          : "Menghitung..."}
                      </span>
                    </div>
                  </div>

                  <div className="map-preview-list">
                    {preview.data.strongest && (
                      <div className="map-preview-row">
                        <span className="map-preview-label">Kejadian terkuat</span>
                        <span className="map-preview-text">
                          M {fmtMag(preview.data.strongest.magnitude)}
                          {preview.data.strongest.magnitudeType
                            ? ` ${preview.data.strongest.magnitudeType}`
                            : ""}{" "}
                          · {preview.data.strongest.place ? fmtPlaceId(preview.data.strongest.place) : preview.data.strongest.regionGroup}
                          {" · "}
                          {fmtUtc(preview.data.strongest.eventTimeUtc)}
                        </span>
                      </div>
                    )}
                    {preview.data.latest && (
                      <div className="map-preview-row">
                        <span className="map-preview-label">Terbaru di cluster</span>
                        <span className="map-preview-text">
                          M {fmtMag(preview.data.latest.magnitude)} ·{" "}
                          {fmtUtc(preview.data.latest.eventTimeUtc)}
                        </span>
                      </div>
                    )}
                    {preview.data.topRegions.length > 0 && (
                      <div className="map-preview-row">
                        <span className="map-preview-label">Sebaran wilayah</span>
                        <span className="map-preview-text">
                          {preview.data.topRegions
                            .map((r) => `${r.name} (${fmtInt(r.count)})`)
                            .join(" · ")}
                        </span>
                      </div>
                    )}
                    <div className="map-preview-row">
                      <span className="map-preview-label">Komposisi kedalaman</span>
                      <span className="map-preview-text">
                        Dangkal {fmtInt(preview.data.shallowCount)} · Menengah{" "}
                        {fmtInt(preview.data.midCount)} · Dalam {fmtInt(preview.data.deepCount)}
                      </span>
                    </div>
                  </div>

                  {preview.pinned ? (
                    <div className="map-preview-actions">
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => {
                          if (preview.data.kind === "cluster") {
                            handleZoomCluster(preview.data.clusterId, preview.data.coords);
                          }
                        }}
                      >
                        Perbesar area
                      </button>
                      {preview.data.strongest && (
                        <button
                          type="button"
                          className="btn"
                          onClick={() => {
                            if (preview.data.kind === "cluster" && preview.data.strongest) {
                              handleOpenEventDetail(preview.data.strongest);
                            }
                          }}
                        >
                          Detail terkuat
                        </button>
                      )}
                    </div>
                  ) : (
                    <div className="map-preview-hint">
                      Klik lingkaran untuk mengunci pratinjau, perbesar area, atau buka detail terkuat.
                    </div>
                  )}
                </>
              )}

              {preview.data.kind === "event" && (
                <>
                  <div className="map-preview-head">
                    <div>
                      <div className="map-preview-eyebrow">
                        {preview.data.event.regionGroup}
                        {preview.data.event.regionName
                          ? ` · ${fmtRegionNameId(preview.data.event.regionName)}`
                          : ""}
                      </div>
                      <div className="map-preview-title">
                        <span
                          className="map-preview-dot"
                          style={{
                            background: magColor(
                              preview.data.event.magnitude,
                              preview.data.event.magBand
                            ),
                          }}
                          aria-hidden="true"
                        />
                        M {fmtMag(preview.data.event.magnitude)}
                        {preview.data.event.magnitudeType
                          ? ` ${preview.data.event.magnitudeType}`
                          : ""}
                      </div>
                    </div>
                    {preview.pinned && (
                      <button
                        ref={previewCloseBtnRef}
                        type="button"
                        className="btn map-preview-close"
                        onClick={closePreview}
                        aria-label="Tutup pratinjau"
                      >
                        Tutup
                      </button>
                    )}
                  </div>

                  <div className="map-preview-place">
                    {preview.data.event.place
                      ? fmtPlaceId(preview.data.event.place)
                      : "Deskripsi lokasi tidak tersedia"}
                  </div>

                  <div className="map-preview-metrics">
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Kedalaman</span>
                      <span className="map-preview-val">
                        {fmtDepth(preview.data.event.depthKm)}
                      </span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Kategori kedalaman</span>
                      <span className="map-preview-val">
                        {depthBandLabel(preview.data.event.depthBand)}
                      </span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Waktu (UTC)</span>
                      <span className="map-preview-val">
                        {fmtUtc(preview.data.event.eventTimeUtc)}
                      </span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Koordinat</span>
                      <span className="map-preview-val">
                        {fmtCoords(preview.data.event.lat, preview.data.event.lon, 2)}
                      </span>
                    </div>
                  </div>

                  {preview.pinned ? (
                    <div className="map-preview-actions">
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => {
                          if (preview.data.kind === "event") {
                            handleOpenEventDetail(preview.data.event);
                          }
                        }}
                      >
                        Buka detail lengkap
                      </button>
                    </div>
                  ) : (
                    <div className="map-preview-hint">
                      Klik titik untuk mengunci pratinjau dan membuka detail lengkap.
                    </div>
                  )}
                </>
              )}

              {preview.data.kind === "region" && (
                <>
                  <div className="map-preview-head">
                    <div>
                      <div className="map-preview-eyebrow">
                        {preview.data.isIndonesia ? "Daratan Indonesia" : "Wilayah Tetangga"}
                      </div>
                      <div className="map-preview-title">
                        {preview.data.regionGroup} · {fmtInt(preview.data.count)} gempa
                      </div>
                    </div>
                    {preview.pinned && (
                      <button
                        ref={previewCloseBtnRef}
                        type="button"
                        className="btn map-preview-close"
                        onClick={closePreview}
                        aria-label="Tutup pratinjau"
                      >
                        Tutup
                      </button>
                    )}
                  </div>

                  <div className="map-preview-metrics">
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Proporsi katalog</span>
                      <span className="map-preview-val">{fmtPct(preview.data.pctCatalog)}</span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Terkuat di daratan</span>
                      <span className="map-preview-val">
                        {preview.data.maxMag !== null
                          ? `M ${fmtMag(preview.data.maxMag)}`
                          : "Tidak tersedia"}
                      </span>
                    </div>
                    {preview.data.isIndonesia && (
                      <div className="map-preview-metric">
                        <span className="map-preview-label">Porsi daratan IDN</span>
                        <span className="map-preview-val">{fmtPct(preview.data.pctMainland)}</span>
                      </div>
                    )}
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Kedalaman median</span>
                      <span className="map-preview-val">
                        {fmtDepth(preview.data.medianDepthKm)}
                      </span>
                    </div>
                  </div>

                  {preview.data.strongest && (
                    <div className="map-preview-list">
                      <div className="map-preview-row">
                        <span className="map-preview-label">Kejadian terkuat</span>
                        <span className="map-preview-text">
                          M {fmtMag(preview.data.strongest.magnitude)} ·{" "}
                          {preview.data.strongest.place
                            ? fmtPlaceId(preview.data.strongest.place)
                            : preview.data.regionGroup}{" "}
                          · {fmtUtc(preview.data.strongest.eventTimeUtc)}
                        </span>
                      </div>
                    </div>
                  )}

                  {preview.pinned && preview.data.strongest ? (
                    <div className="map-preview-actions">
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => {
                          if (preview.data.kind === "region" && preview.data.strongest) {
                            handleOpenEventDetail(preview.data.strongest);
                          }
                        }}
                      >
                        Detail terkuat
                      </button>
                    </div>
                  ) : !preview.pinned ? (
                    <div className="map-preview-hint">
                      Klik wilayah untuk mengunci pratinjau.
                    </div>
                  ) : null}
                </>
              )}

              {preview.data.kind === "grid" && (
                <>
                  <div className="map-preview-head">
                    <div>
                      <div className="map-preview-eyebrow">Grid Historis {preview.data.stepDeg}°</div>
                      <div className="map-preview-title">
                        {fmtInt(preview.data.count)} gempa di sel ini
                      </div>
                    </div>
                    {preview.pinned && (
                      <button
                        ref={previewCloseBtnRef}
                        type="button"
                        className="btn map-preview-close"
                        onClick={closePreview}
                        aria-label="Tutup pratinjau"
                      >
                        Tutup
                      </button>
                    )}
                  </div>

                  <div className="map-preview-metrics">
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Batas bujur</span>
                      <span className="map-preview-val">
                        {preview.data.minLon}° hingga {preview.data.maxLon}°
                      </span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Batas lintang</span>
                      <span className="map-preview-val">
                        {preview.data.minLat}° hingga {preview.data.maxLat}°
                      </span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Terkuat di sel</span>
                      <span className="map-preview-val">
                        {preview.data.maxMag !== null
                          ? `M ${fmtMag(preview.data.maxMag)}`
                          : "Tidak tersedia"}
                      </span>
                    </div>
                    <div className="map-preview-metric">
                      <span className="map-preview-label">Kedalaman median</span>
                      <span className="map-preview-val">
                        {fmtDepth(preview.data.medianDepthKm)}
                      </span>
                    </div>
                  </div>

                  {preview.pinned && preview.data.strongest ? (
                    <div className="map-preview-actions">
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => {
                          if (preview.data.kind === "grid" && preview.data.strongest) {
                            handleOpenEventDetail(preview.data.strongest);
                          }
                        }}
                      >
                        Detail terkuat
                      </button>
                    </div>
                  ) : !preview.pinned ? (
                    <div className="map-preview-hint">
                      Klik sel grid untuk mengunci pratinjau.
                    </div>
                  ) : null}
                </>
              )}
            </div>
          )}
        </div>
      )}

      {layerMode === "epicenter" && (
        <div className="map-legend" aria-label="Legenda magnitudo">
          <strong>Magnitudo:</strong>
          {MAG_BAND_OPTIONS.map((opt) => (
            <span key={opt.value} className="legend-item">
              <span
                className="legend-dot"
                style={{
                  width: `${opt.diameter}px`,
                  height: `${opt.diameter}px`,
                  background: opt.color,
                }}
                aria-hidden="true"
              />
              <span>{opt.label}</span>
            </span>
          ))}
          <span className="legend-item">
            <span
              className="legend-dot"
              style={{ width: 14, height: 14, background: "#7A4B2A", borderColor: "#FFFFFF" }}
              aria-hidden="true"
            />
            <span>Cluster (jumlah titik)</span>
          </span>
        </div>
      )}

      {layerMode === "region" && (
        <div className="map-note">
          Hanya menghitung episenter di daratan. Lapisan peta ditampilkan dari Natural Earth 1:10m (Public Domain); klasifikasi sebenarnya dihitung di backend.
        </div>
      )}

      {layerMode === "grid" && (
        <>
          <div className="map-legend" aria-label="Legenda kepadatan grid historis">
            <strong>Kepadatan sel ({gridStep}°):</strong>
            {(
              [
                { label: "1-19", color: "#EFE2D5" },
                { label: "20-99", color: "#D2AC88" },
                { label: "100-399", color: "#A87248" },
                { label: ">=400 kejadian", color: "#7A4B2A" },
              ] as const
            ).map((step) => (
              <span key={step.label} className="legend-item">
                <span
                  className="grid-swatch"
                  style={{ background: step.color }}
                  aria-hidden="true"
                />
                <span>{step.label}</span>
              </span>
            ))}
          </div>

          {gridData?.metrics && (
            <div className="grid-metrics-box" aria-label="Metrik kepadatan dan sparsity grid historis">
              <div className="grid-metrics-strip">
                <div className="grid-metric-tile">
                  <span className="stat-label">Sel terisi ({gridStep}°)</span>
                  <strong className="grid-metric-val">
                    {fmtInt(gridData.metrics.occupied_cells)} / {fmtInt(gridData.metrics.total_grid_cells)}
                  </strong>
                  <span className="stat-meta">Okupansi {fmtPct(gridData.metrics.occupancy_pct)}</span>
                </div>
                <div className="grid-metric-tile">
                  <span className="stat-label">Sparsity (sel kosong)</span>
                  <strong className="grid-metric-val">{fmtPct(gridData.metrics.sparsity_pct)}</strong>
                  <span className="stat-meta">{fmtInt(gridData.metrics.empty_cells)} sel tanpa catatan</span>
                </div>
                <div className="grid-metric-tile">
                  <span className="stat-label">Rata-rata / median per sel</span>
                  <strong className="grid-metric-val">
                    {fmtMag(gridData.metrics.mean_events_per_occupied_cell)} / {fmtMag(gridData.metrics.median_events_per_occupied_cell)}
                  </strong>
                  <span className="stat-meta">P90: {fmtInt(gridData.metrics.p90_events_per_occupied_cell)} kejadian</span>
                </div>
                <div className="grid-metric-tile">
                  <span className="stat-label">Kepadatan maksimum sel</span>
                  <strong className="grid-metric-val">{fmtInt(gridData.metrics.max_events_in_cell)}</strong>
                  <span className="stat-meta">Dari {fmtInt(gridData.metrics.total_events)} kejadian filter aktif</span>
                </div>
              </div>

              {gridData.comparison && gridData.comparison.length > 0 && (
                <div className="data-table-wrap">
                  <table className="data-table grid-compare-table">
                    <thead>
                      <tr>
                        <th>Kandidat grid</th>
                        <th className="num">Sel terisi</th>
                        <th className="num">Sparsity</th>
                        <th className="num">Rata-rata / sel</th>
                        <th className="num">Median / sel</th>
                        <th className="num">Maks / sel</th>
                      </tr>
                    </thead>
                    <tbody>
                      {gridData.comparison.map((row) => {
                        const isActive = row.step_deg === gridStep;
                        return (
                          <tr
                            key={row.step_deg}
                            className={`clickable-row${isActive ? " is-active-filter" : ""}`}
                            onClick={() => onGridStepChange(row.step_deg)}
                          >
                            <td>
                              <button
                                type="button"
                                className="row-action-btn"
                                aria-pressed={isActive}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onGridStepChange(row.step_deg);
                                }}
                              >
                                Grid {row.step_deg}° ({fmtInt(row.total_grid_cells)} sel)
                                {isActive ? " · Aktif" : ""}
                              </button>
                            </td>
                            <td className="num">
                              {fmtInt(row.occupied_cells)} ({fmtPct(row.occupancy_pct)})
                            </td>
                            <td className="num">{fmtPct(row.sparsity_pct)}</td>
                            <td className="num">{fmtMag(row.mean_events_per_occupied_cell)}</td>
                            <td className="num">{fmtMag(row.median_events_per_occupied_cell)}</td>
                            <td className="num">
                              <strong>{fmtInt(row.max_events_in_cell)}</strong>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          <div className="map-note">
            Grid historis {gridStep}° bersifat eksplorasi sekunder terhadap klasifikasi wilayah. Sel kosong tidak membuktikan nihil gempa.
          </div>
        </>
      )}
    </section>
  );
};
