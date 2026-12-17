import {
  ClusterProfileKey,
  ClustersResponse,
  DistributionsResponse,
  EventDetailResponse,
  EventsGeoJsonResponse,
  EventsListResponse,
  FeedStatusResponse,
  FilterState,
  GridResponse,
  NearestDistanceThreshold,
  NearestIslandsResponse,
  RegionsResponse,
  SummaryResponse,
  TrendGranularity,
  TrendsResponse,
} from "../types";

const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) || "/api/v1";

function buildSharedParams(filters: FilterState): URLSearchParams {
  const p = new URLSearchParams();
  if (filters.start) p.set("start", filters.start);
  if (filters.end) p.set("end", filters.end);
  if (filters.regions.length > 0) p.set("region", filters.regions.join(","));
  if (filters.magBands.length > 0) p.set("mag_band", filters.magBands.join(","));
  if (filters.depthBands.length > 0) p.set("depth_band", filters.depthBands.join(","));
  if (filters.mode === "replay") p.set("dataset", "replay");
  return p;
}

async function fetchJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const resp = await fetch(url, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  if (!resp.ok) {
    throw new Error(`Permintaan gagal (HTTP ${resp.status})`);
  }
  return (await resp.json()) as T;
}

export function fetchFeedStatus(signal?: AbortSignal): Promise<FeedStatusResponse> {
  return fetchJson<FeedStatusResponse>(`${API_BASE}/feed-status`, signal);
}

export function fetchSummary(filters: FilterState, signal?: AbortSignal): Promise<SummaryResponse> {
  const p = buildSharedParams(filters);
  return fetchJson<SummaryResponse>(`${API_BASE}/analytics/summary?${p.toString()}`, signal);
}

export function fetchRegions(filters: FilterState, signal?: AbortSignal): Promise<RegionsResponse> {
  const p = buildSharedParams(filters);
  return fetchJson<RegionsResponse>(`${API_BASE}/analytics/regions?${p.toString()}`, signal);
}

export function fetchNearestIslands(
  filters: FilterState,
  threshold: NearestDistanceThreshold,
  signal?: AbortSignal
): Promise<NearestIslandsResponse> {
  const p = buildSharedParams(filters);
  if (threshold === "all") {
    p.set("unbounded", "true");
  } else {
    p.set("max_distance_km", String(threshold));
  }
  return fetchJson<NearestIslandsResponse>(
    `${API_BASE}/analytics/nearest-islands?${p.toString()}`,
    signal
  );
}

export function fetchDistributions(filters: FilterState, signal?: AbortSignal): Promise<DistributionsResponse> {
  const p = buildSharedParams(filters);
  return fetchJson<DistributionsResponse>(`${API_BASE}/analytics/distributions?${p.toString()}`, signal);
}

export function fetchTrends(
  filters: FilterState,
  granularity: TrendGranularity,
  signal?: AbortSignal
): Promise<TrendsResponse> {
  const p = buildSharedParams(filters);
  p.set("granularity", granularity);
  return fetchJson<TrendsResponse>(`${API_BASE}/analytics/trends?${p.toString()}`, signal);
}

export function fetchGrid(filters: FilterState, step: 2 | 4, signal?: AbortSignal): Promise<GridResponse> {
  const p = buildSharedParams(filters);
  p.set("step", String(step));
  return fetchJson<GridResponse>(`${API_BASE}/analytics/grid?${p.toString()}`, signal);
}

export function fetchClusters(
  filters: FilterState,
  profile: ClusterProfileKey,
  signal?: AbortSignal
): Promise<ClustersResponse> {
  const p = buildSharedParams(filters);
  p.set("profile", profile);
  p.set("limit", "100");
  return fetchJson<ClustersResponse>(`${API_BASE}/analytics/clusters?${p.toString()}`, signal);
}

export function fetchEventsList(
  filters: FilterState,
  perPage = 25,
  signal?: AbortSignal
): Promise<EventsListResponse> {
  const p = buildSharedParams(filters);
  p.set("format", "list");
  p.set("page", String(filters.page));
  p.set("per_page", String(perPage));
  return fetchJson<EventsListResponse>(`${API_BASE}/events?${p.toString()}`, signal);
}

export function fetchEventsGeoJson(filters: FilterState, signal?: AbortSignal): Promise<EventsGeoJsonResponse> {
  const p = buildSharedParams(filters);
  p.set("format", "geojson");
  return fetchJson<EventsGeoJsonResponse>(`${API_BASE}/events?${p.toString()}`, signal);
}

export function fetchEventDetail(
  source: string,
  eventId: string,
  dataset: "production" | "replay",
  signal?: AbortSignal
): Promise<EventDetailResponse> {
  const qs = dataset === "replay" ? "?dataset=replay" : "";
  return fetchJson<EventDetailResponse>(
    `${API_BASE}/events/${encodeURIComponent(source)}/${encodeURIComponent(eventId)}${qs}`,
    signal
  );
}
