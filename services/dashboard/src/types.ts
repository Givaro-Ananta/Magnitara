export type FeedMode = "live" | "historis" | "replay";
export type PeriodPreset = "30d" | "1y" | "all" | "custom";
export type MapLayerMode = "epicenter" | "region" | "grid" | "clusters";
export type TrendGranularity = "year" | "month";
export type RegionViewMode = "land" | "nearest";
export type NearestDistanceThreshold = 50 | 100 | 200 | "all";
export type ClusterProfileKey = "tight" | "standard" | "broad";

export interface FilterState {
  mode: FeedMode;
  preset: PeriodPreset;
  start: string;
  end: string;
  regions: string[];
  magBands: string[];
  depthBands: string[];
  page: number;
}

export interface EventItem {
  source: string;
  source_event_id: string;
  event_time_utc: string;
  source_updated_at: string | null;
  ingested_at_utc: string;
  lat: number;
  lon: number;
  depth_km: number | null;
  magnitude: number | null;
  magnitude_type: string | null;
  source_url: string | null;
  mode: string;
  mag_band: string;
  depth_band: string;
  is_depth_extreme: boolean;
  region_group: string;
  region_code: string;
  region_name: string | null;
  country_iso: string | null;
  nearest_island_group: string | null;
  nearest_island_name: string | null;
  nearest_island_distance_km: number | null;
  revision_count: number;
  place: string | null;
  review_status: string | null;
}

export interface EventsListResponse {
  dataset: string;
  total: number;
  page: number;
  per_page: number;
  items: EventItem[];
}

export interface EventGeoJsonFeature {
  type: "Feature";
  id: string;
  geometry: {
    type: "Point";
    coordinates: [number, number, number | null];
  };
  properties: {
    source: string;
    source_event_id: string;
    event_time_utc: string;
    magnitude: number | null;
    magnitude_type: string | null;
    depth_km: number | null;
    mag_band: string;
    depth_band: string;
    is_depth_extreme: boolean;
    region_group: string;
    region_name: string | null;
    nearest_island_group: string | null;
    nearest_island_name: string | null;
    nearest_island_distance_km: number | null;
    place: string | null;
  };
}

export interface EventsGeoJsonResponse {
  type: "FeatureCollection";
  dataset: string;
  count: number;
  features: EventGeoJsonFeature[];
}

export interface EventRevision {
  revision_id: number;
  source_updated_at: string | null;
  ingested_at_utc: string;
  magnitude: number | null;
  magnitude_type: string | null;
  depth_km: number | null;
  mode: string;
  payload_hash: string;
  is_active: boolean;
  filter_eligible: boolean;
}

export interface EventDetailResponse {
  dataset: string;
  event: EventItem & {
    is_active: boolean;
    filter_eligible: boolean;
    reference_version: string;
    rules_version: string;
    source_attributes: Record<string, unknown>;
  };
  revisions: EventRevision[];
}

export interface SummaryResponse {
  dataset: string;
  total_events: number;
  max_magnitude: number | null;
  max_magnitude_time_utc: string | null;
  min_magnitude: number | null;
  avg_magnitude: number | null;
  min_depth_km: number | null;
  max_depth_km: number | null;
  median_depth_km: number | null;
  null_depth_count: number;
  extreme_depth_count: number;
  indonesia_mainland_events: number;
  offshore_events: number;
  neighbor_events: number;
  latest_event_time_utc: string | null;
  partial_year_notice: {
    year: number;
    is_partial: boolean;
    cutoff_utc: string;
  };
  disclaimer: string;
}

export interface RegionsResponse {
  dataset: string;
  total_events: number;
  reconciled: boolean;
  categories: Array<{
    region_group: string;
    count: number;
    proportion_pct: number;
  }>;
  indonesia_mainland: {
    total: number;
    ranking: Array<{
      region_group: string;
      count: number;
      pct_of_idn_mainland: number;
      pct_of_all_catalog: number;
    }>;
    note: string;
  };
}

export interface NearestIslandGroupRow {
  rank: number;
  island_group: string;
  offshore_near_count: number;
  pct_of_offshore: number;
  min_distance_km: number | null;
  median_distance_km: number | null;
  max_distance_km: number | null;
  max_magnitude: number | null;
}

export interface NearestIslandsResponse {
  dataset: string;
  threshold_km: number | null;
  method: string;
  total_filtered_events: number;
  total_offshore_events: number;
  within_threshold_count: number;
  within_threshold_pct_of_offshore: number;
  beyond_threshold_count: number;
  beyond_threshold_pct_of_offshore: number;
  offshore_min_distance_km: number | null;
  offshore_median_distance_km: number | null;
  offshore_max_distance_km: number | null;
  reconciled: boolean;
  groups: NearestIslandGroupRow[];
  disclaimer: string;
}

export interface DistributionsResponse {
  dataset: string;
  total_events: number;
  reconciled: boolean;
  magnitude_bands: Array<{ band: string; count: number }>;
  depth_bands: Array<{ band: string; count: number; extreme_count: number }>;
  note: string;
}

export interface TrendsResponse {
  dataset: string;
  granularity: TrendGranularity;
  partial_year_notice: {
    year: number;
    is_partial: boolean;
    cutoff_utc: string;
  };
  series: Array<{
    period: string;
    total: number;
    is_partial: boolean;
    cutoff_utc: string | null;
    by_region: Record<string, number>;
  }>;
}

export interface GridResponse {
  dataset: string;
  step_deg: number;
  total_grid_cells: number;
  occupied_cells: number;
  total_events: number;
  cells: Array<{
    ix: number;
    iy: number;
    min_lon: number;
    max_lon: number;
    min_lat: number;
    max_lat: number;
    count: number;
  }>;
}

export interface ClusterProfileSummary {
  profile_key: ClusterProfileKey;
  label: string;
  description: string;
  algorithm_version: string;
  eps_km: number;
  eps_days: number;
  min_samples: number;
  total_events: number;
  clustered_events: number;
  noise_events: number;
  clustered_pct: number;
  cluster_count: number;
  computed_at_utc: string;
}

export interface ClusterItem {
  rank: number;
  cluster_id: number;
  event_count: number;
  matched_event_count: number;
  core_count: number;
  border_count: number;
  start_time_utc: string;
  end_time_utc: string;
  duration_days: number;
  centroid_lat: number;
  centroid_lon: number;
  radius_km: number;
  max_magnitude: number | null;
  median_magnitude: number | null;
  median_depth_km: number | null;
  peak_source: string;
  peak_event_id: string;
  peak_event_time_utc: string;
  peak_place: string | null;
  dominant_region_group: string;
  dominant_nearest_island: string | null;
  offshore_ratio: number;
  hull_geometry: GeoJSON.Geometry | null;
}

export interface ClustersResponse {
  dataset: string;
  profile_key: ClusterProfileKey;
  selected_profile: ClusterProfileSummary | null;
  available_profiles: ClusterProfileSummary[];
  total_filtered_events: number;
  clustered_events: number;
  noise_events: number;
  clustered_pct: number;
  active_cluster_count: number;
  reconciled: boolean;
  clusters: ClusterItem[];
  disclaimer: string;
}

export interface FeedStatusResponse {
  feed_name: string;
  active_mode: string;
  poll_interval_seconds: number;
  last_attempt_at_utc: string | null;
  last_success_at_utc: string | null;
  consecutive_failures: number;
  last_event_count: number | null;
  last_error: string | null;
  data_age_seconds: number | null;
  is_stale: boolean;
  disclaimer: string;
}

export const IDN_REGION_GROUPS = [
  "Sumatra",
  "Jawa",
  "Kalimantan",
  "Sulawesi",
  "Bali–Nusa Tenggara",
  "Maluku",
  "Papua",
] as const;

export const NON_LAND_REGION_GROUPS = [
  "Negara tetangga",
  "Lepas pantai",
  "Tidak terpetakan",
] as const;

export const ALL_REGION_GROUPS = [
  ...IDN_REGION_GROUPS,
  ...NON_LAND_REGION_GROUPS,
] as const;

export const MAG_BAND_OPTIONS = [
  { value: "4.5-<5.0", label: "4,5 hingga <5,0", color: "#F2C14E", diameter: 8 },
  { value: "5.0-<6.0", label: "5,0 hingga <6,0", color: "#E8833A", diameter: 12 },
  { value: "6.0-<7.0", label: "6,0 hingga <7,0", color: "#C8432F", diameter: 18 },
  { value: ">=7.0", label: ">=7,0", color: "#6E1B3A", diameter: 26 },
] as const;

export const DEPTH_BAND_OPTIONS = [
  { value: "dangkal", label: "Dangkal (<70 km)" },
  { value: "menengah", label: "Menengah (70 hingga <300 km)" },
  { value: "dalam", label: "Dalam (>=300 km)" },
  { value: "tidak_diketahui", label: "Tidak diketahui" },
] as const;
