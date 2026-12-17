"""Deterministic Spatio-Temporal DBSCAN (ST-DBSCAN) for recorded seismic catalogs.

Implements Birant & Kut (2007) density-based clustering over joint geodetic
Haversine distance (eps_km) and temporal proximity (eps_days), using pure
Python stdlib so both offline CI and local batch runs require zero extra
ML dependencies.

Scope boundary (PRD §3.3):
- Exploratory grouping of already-recorded earthquakes (M >= 4.5).
- Never replaces deterministic GADM v4.1 land classification.
- Makes zero claims of earthquake prediction, aftershock forecasting, or hazard.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, deque
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from statistics import median
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

EARTH_RADIUS_KM = 6371.0088
ALGORITHM_VERSION = "st-dbscan-haversine-v1"


@dataclass(frozen=True)
class StDbscanProfile:
    profile_key: str
    label: str
    eps_km: float
    eps_days: float
    min_samples: int
    description: str


DEFAULT_PROFILES: Tuple[StDbscanProfile, ...] = (
    StDbscanProfile(
        profile_key="tight",
        label="Ketat (35 km / 7 hari)",
        eps_km=35.0,
        eps_days=7.0,
        min_samples=8,
        description="Fokus pada sekuens padat jangka pendek dengan radius geodetik sempit.",
    ),
    StDbscanProfile(
        profile_key="standard",
        label="Standar (50 km / 14 hari)",
        eps_km=50.0,
        eps_days=14.0,
        min_samples=10,
        description="Profil acuan untuk mengidentifikasi sekuens dan swarm regional tercatat.",
    ),
    StDbscanProfile(
        profile_key="broad",
        label="Luas (75 km / 30 hari)",
        eps_km=75.0,
        eps_days=30.0,
        min_samples=15,
        description="Menangkap rangkaian aktivitas ruang-waktu berdurasi menengah pada segmen lebih lebar.",
    ),
)

PROFILES_BY_KEY: Dict[str, StDbscanProfile] = {p.profile_key: p for p in DEFAULT_PROFILES}


@dataclass(frozen=True)
class SeismicPoint:
    source: str
    source_event_id: str
    event_time_utc: str
    epoch_sec: float
    lat: float
    lon: float
    magnitude: Optional[float]
    depth_km: Optional[float]
    region_group: str
    nearest_island_group: Optional[str] = None
    place: Optional[str] = None


@dataclass(frozen=True)
class ClusterMember:
    source: str
    source_event_id: str
    cluster_id: int
    is_core: bool


@dataclass(frozen=True)
class ClusterSummary:
    cluster_id: int
    event_count: int
    core_count: int
    border_count: int
    start_time_utc: str
    end_time_utc: str
    duration_days: float
    centroid_lat: float
    centroid_lon: float
    radius_km: float
    max_magnitude: Optional[float]
    median_magnitude: Optional[float]
    median_depth_km: Optional[float]
    peak_source: str
    peak_event_id: str
    peak_event_time_utc: str
    peak_place: Optional[str]
    dominant_region_group: str
    dominant_nearest_island: Optional[str]
    offshore_ratio: float
    members: Tuple[ClusterMember, ...]


@dataclass(frozen=True)
class StDbscanResult:
    profile: StDbscanProfile
    total_events: int
    clustered_events: int
    noise_events: int
    clustered_pct: float
    cluster_count: int
    clusters: Tuple[ClusterSummary, ...]


def parse_utc_epoch(iso_ts: str) -> float:
    cleaned = iso_ts.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers on mean Earth sphere (IUGG WGS84)."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = phi2 - phi1
    dlam = math.radians(lon2 - lon1)
    sin_dphi = math.sin(dphi * 0.5)
    sin_dlam = math.sin(dlam * 0.5)
    a = sin_dphi * sin_dphi + math.cos(phi1) * math.cos(phi2) * sin_dlam * sin_dlam
    # Clamp numerical overshoot slightly above 1.0 for antipodal points.
    a = min(1.0, max(0.0, a))
    return 2.0 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def _fast_haversine_km(
    lat1_rad: float,
    lon1_rad: float,
    cos_lat1: float,
    lat2_rad: float,
    lon2_rad: float,
    cos_lat2: float,
) -> float:
    dphi = lat2_rad - lat1_rad
    dlam = lon2_rad - lon1_rad
    sin_dphi = math.sin(dphi * 0.5)
    sin_dlam = math.sin(dlam * 0.5)
    a = sin_dphi * sin_dphi + cos_lat1 * cos_lat2 * sin_dlam * sin_dlam
    if a >= 1.0:
        return math.pi * EARTH_RADIUS_KM
    return 2.0 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def run_st_dbscan(
    points: Sequence[SeismicPoint],
    profile: StDbscanProfile,
) -> StDbscanResult:
    """Execute exact deterministic ST-DBSCAN on a sequence of SeismicPoint records."""
    if profile.eps_km <= 0.0:
        raise ValueError(f"eps_km must be positive, got {profile.eps_km}")
    if profile.eps_days <= 0.0:
        raise ValueError(f"eps_days must be positive, got {profile.eps_days}")
    if profile.min_samples < 2:
        raise ValueError(f"min_samples must be >= 2, got {profile.min_samples}")

    ordered = sorted(
        points,
        key=lambda p: (p.epoch_sec, p.source, p.source_event_id),
    )
    n = len(ordered)
    if n == 0:
        return StDbscanResult(
            profile=profile,
            total_events=0,
            clustered_events=0,
            noise_events=0,
            clustered_pct=0.0,
            cluster_count=0,
            clusters=(),
        )

    epochs = [p.epoch_sec for p in ordered]
    lats = [p.lat for p in ordered]
    lat_rads = [math.radians(p.lat) for p in ordered]
    lon_rads = [math.radians(p.lon) for p in ordered]
    cos_lats = [math.cos(r) for r in lat_rads]

    eps_sec = profile.eps_days * 86400.0
    eps_km = profile.eps_km
    min_samples = profile.min_samples
    # Conservative latitude pre-filter (1 deg lat >= 110.574 km everywhere on Earth).
    lat_deg_bound = (eps_km / 110.574) + 0.01

    def region_query(idx: int) -> List[int]:
        t0 = epochs[idx]
        lo = bisect_left(epochs, t0 - eps_sec)
        hi = bisect_right(epochs, t0 + eps_sec)
        lat0 = lats[idx]
        lat0_r = lat_rads[idx]
        lon0_r = lon_rads[idx]
        cos0 = cos_lats[idx]
        found: List[int] = []
        for j in range(lo, hi):
            if j == idx:
                found.append(j)
                continue
            if abs(lats[j] - lat0) > lat_deg_bound:
                continue
            if _fast_haversine_km(lat0_r, lon0_r, cos0, lat_rads[j], lon_rads[j], cos_lats[j]) <= eps_km:
                found.append(j)
        return found

    # 0 = unvisited, -1 = noise, >0 = raw cluster id
    labels = [0] * n
    is_core = [False] * n
    raw_cluster_id = 0

    for i in range(n):
        if labels[i] != 0:
            continue
        neighbors = region_query(i)
        if len(neighbors) < min_samples:
            labels[i] = -1
            continue

        raw_cluster_id += 1
        cid = raw_cluster_id
        labels[i] = cid
        is_core[i] = True

        queue = deque(nb for nb in neighbors if nb != i)
        in_queue = set(queue)

        while queue:
            q = queue.popleft()
            if labels[q] == -1:
                labels[q] = cid
                continue
            if labels[q] != 0:
                continue
            labels[q] = cid
            q_neighbors = region_query(q)
            if len(q_neighbors) >= min_samples:
                is_core[q] = True
                for nb in q_neighbors:
                    if labels[nb] in (0, -1) and nb not in in_queue:
                        queue.append(nb)
                        in_queue.add(nb)

    grouped: Dict[int, List[int]] = {}
    for idx, cid in enumerate(labels):
        if cid > 0:
            grouped.setdefault(cid, []).append(idx)

    draft_clusters: List[Tuple[Tuple, ClusterSummary]] = []
    for raw_cid, indices in grouped.items():
        pts = [ordered[idx] for idx in indices]
        count = len(pts)
        core_count = sum(1 for idx in indices if is_core[idx])
        border_count = count - core_count

        start_pt = pts[0]
        end_pt = pts[-1]
        duration_days = round((end_pt.epoch_sec - start_pt.epoch_sec) / 86400.0, 2)

        centroid_lat = round(sum(p.lat for p in pts) / count, 4)
        centroid_lon = round(sum(p.lon for p in pts) / count, 4)
        radius_km = round(
            max(haversine_km(centroid_lat, centroid_lon, p.lat, p.lon) for p in pts),
            2,
        )

        mags = [p.magnitude for p in pts if p.magnitude is not None]
        depths = [p.depth_km for p in pts if p.depth_km is not None]
        max_mag = round(max(mags), 2) if mags else None
        median_mag = round(float(median(mags)), 2) if mags else None
        median_depth = round(float(median(depths)), 2) if depths else None

        peak_pt = max(
            pts,
            key=lambda p: (
                p.magnitude if p.magnitude is not None else -1.0,
                -p.epoch_sec,
                p.source_event_id,
            ),
        )

        region_counts = Counter(p.region_group for p in pts)
        dominant_region = sorted(region_counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

        offshore_pts = [p for p in pts if p.region_group == "Lepas pantai"]
        offshore_ratio = round((len(offshore_pts) * 100.0) / count, 2)

        nearest_islands = [
            p.nearest_island_group
            for p in offshore_pts
            if p.nearest_island_group
        ]
        dominant_nearest: Optional[str] = None
        if nearest_islands:
            ni_counts = Counter(nearest_islands)
            dominant_nearest = sorted(ni_counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]

        sort_key = (
            -count,
            -(max_mag if max_mag is not None else -1.0),
            start_pt.epoch_sec,
            peak_pt.source_event_id,
        )
        # Placeholder cluster_id=0; assigned deterministically 1..K below.
        summary = ClusterSummary(
            cluster_id=0,
            event_count=count,
            core_count=core_count,
            border_count=border_count,
            start_time_utc=start_pt.event_time_utc,
            end_time_utc=end_pt.event_time_utc,
            duration_days=duration_days,
            centroid_lat=centroid_lat,
            centroid_lon=centroid_lon,
            radius_km=radius_km,
            max_magnitude=max_mag,
            median_magnitude=median_mag,
            median_depth_km=median_depth,
            peak_source=peak_pt.source,
            peak_event_id=peak_pt.source_event_id,
            peak_event_time_utc=peak_pt.event_time_utc,
            peak_place=peak_pt.place,
            dominant_region_group=dominant_region,
            dominant_nearest_island=dominant_nearest,
            offshore_ratio=offshore_ratio,
            members=tuple(
                ClusterMember(
                    source=ordered[idx].source,
                    source_event_id=ordered[idx].source_event_id,
                    cluster_id=0,
                    is_core=is_core[idx],
                )
                for idx in indices
            ),
        )
        draft_clusters.append((sort_key, summary))

    draft_clusters.sort(key=lambda item: item[0])

    ranked_clusters: List[ClusterSummary] = []
    for final_cid, (_, c) in enumerate(draft_clusters, start=1):
        relabelled_members = tuple(
            ClusterMember(
                source=m.source,
                source_event_id=m.source_event_id,
                cluster_id=final_cid,
                is_core=m.is_core,
            )
            for m in c.members
        )
        ranked_clusters.append(
            ClusterSummary(
                cluster_id=final_cid,
                event_count=c.event_count,
                core_count=c.core_count,
                border_count=c.border_count,
                start_time_utc=c.start_time_utc,
                end_time_utc=c.end_time_utc,
                duration_days=c.duration_days,
                centroid_lat=c.centroid_lat,
                centroid_lon=c.centroid_lon,
                radius_km=c.radius_km,
                max_magnitude=c.max_magnitude,
                median_magnitude=c.median_magnitude,
                median_depth_km=c.median_depth_km,
                peak_source=c.peak_source,
                peak_event_id=c.peak_event_id,
                peak_event_time_utc=c.peak_event_time_utc,
                peak_place=c.peak_place,
                dominant_region_group=c.dominant_region_group,
                dominant_nearest_island=c.dominant_nearest_island,
                offshore_ratio=c.offshore_ratio,
                members=relabelled_members,
            )
        )

    clustered_events = sum(c.event_count for c in ranked_clusters)
    noise_events = n - clustered_events
    clustered_pct = round((clustered_events * 100.0) / n, 2)

    return StDbscanResult(
        profile=profile,
        total_events=n,
        clustered_events=clustered_events,
        noise_events=noise_events,
        clustered_pct=clustered_pct,
        cluster_count=len(ranked_clusters),
        clusters=tuple(ranked_clusters),
    )


def summarize_result_dict(result: StDbscanResult, top_n: int = 10) -> dict:
    """Serialize an StDbscanResult to a concise JSON-friendly experiment report."""
    return {
        "profile_key": result.profile.profile_key,
        "label": result.profile.label,
        "eps_km": result.profile.eps_km,
        "eps_days": result.profile.eps_days,
        "min_samples": result.profile.min_samples,
        "description": result.profile.description,
        "algorithm_version": ALGORITHM_VERSION,
        "total_events": result.total_events,
        "clustered_events": result.clustered_events,
        "noise_events": result.noise_events,
        "clustered_pct": result.clustered_pct,
        "cluster_count": result.cluster_count,
        "top_clusters": [
            {
                "cluster_id": c.cluster_id,
                "event_count": c.event_count,
                "core_count": c.core_count,
                "border_count": c.border_count,
                "start_time_utc": c.start_time_utc,
                "end_time_utc": c.end_time_utc,
                "duration_days": c.duration_days,
                "centroid_lat": c.centroid_lat,
                "centroid_lon": c.centroid_lon,
                "radius_km": c.radius_km,
                "max_magnitude": c.max_magnitude,
                "median_magnitude": c.median_magnitude,
                "median_depth_km": c.median_depth_km,
                "peak_event_id": c.peak_event_id,
                "peak_event_time_utc": c.peak_event_time_utc,
                "peak_place": c.peak_place,
                "dominant_region_group": c.dominant_region_group,
                "dominant_nearest_island": c.dominant_nearest_island,
                "offshore_ratio": c.offshore_ratio,
            }
            for c in result.clusters[:top_n]
        ],
    }
