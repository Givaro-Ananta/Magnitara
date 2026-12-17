import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchClusters,
  fetchDistributions,
  fetchEventDetail,
  fetchEventsGeoJson,
  fetchEventsList,
  fetchFeedStatus,
  fetchGrid,
  fetchNearestIslands,
  fetchRegions,
  fetchSummary,
  fetchTrends,
} from "./api/client";
import { AboutSection } from "./components/AboutSection";
import { ClustersPanel } from "./components/ClustersPanel";
import { DistributionsPanel } from "./components/DistributionsPanel";
import { EventDetailDrawer } from "./components/EventDetailDrawer";
import { EventsTable } from "./components/EventsTable";
import { FeedStatusBar } from "./components/FeedStatusBar";
import { FilterBar } from "./components/FilterBar";
import { RecentList } from "./components/RecentList";
import { RegionRanking } from "./components/RegionRanking";
import { SeismicMap } from "./components/SeismicMap";
import { Sidebar } from "./components/Sidebar";
import { StatCards } from "./components/StatCards";
import { TrendsPanel } from "./components/TrendsPanel";
import {
  ClusterItem,
  ClusterProfileKey,
  ClustersResponse,
  DistributionsResponse,
  EventDetailResponse,
  EventItem,
  EventsGeoJsonResponse,
  EventsListResponse,
  FeedMode,
  FeedStatusResponse,
  FilterState,
  GridResponse,
  MapLayerMode,
  NearestDistanceThreshold,
  NearestIslandsResponse,
  RegionViewMode,
  RegionsResponse,
  SummaryResponse,
  TrendGranularity,
  TrendsResponse,
} from "./types";
import {
  defaultFiltersForMode,
  parseFiltersFromUrl,
  writeFiltersToUrl,
} from "./utils/format";

interface PanelAsync<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}

const initPanel = <T,>(): PanelAsync<T> => ({ data: null, loading: true, error: null });

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : "Terjadi kesalahan saat menghubungi API";
}

export const App: React.FC = () => {
  const [filters, setFilters] = useState<FilterState>(() =>
    parseFiltersFromUrl(window.location.search)
  );
  const [activeSection, setActiveSection] = useState("monitoring");
  const [layerMode, setLayerMode] = useState<MapLayerMode>("epicenter");
  const [gridStep, setGridStep] = useState<2 | 4>(2);
  const [granularity, setGranularity] = useState<TrendGranularity>("year");
  const [regionView, setRegionView] = useState<RegionViewMode>("land");
  const [nearestThreshold, setNearestThreshold] = useState<NearestDistanceThreshold>(100);
  const [clusterProfile, setClusterProfile] = useState<ClusterProfileKey>("standard");
  const [focusedCluster, setFocusedCluster] = useState<ClusterItem | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  const [feedState, setFeedState] = useState<PanelAsync<FeedStatusResponse>>(initPanel);
  const [summaryState, setSummaryState] = useState<PanelAsync<SummaryResponse>>(initPanel);
  const [regionsState, setRegionsState] = useState<PanelAsync<RegionsResponse>>(initPanel);
  const [nearestState, setNearestState] = useState<PanelAsync<NearestIslandsResponse>>({
    data: null,
    loading: false,
    error: null,
  });
  const [clustersState, setClustersState] = useState<PanelAsync<ClustersResponse>>(initPanel);
  const [distState, setDistState] = useState<PanelAsync<DistributionsResponse>>(initPanel);
  const [trendsState, setTrendsState] = useState<PanelAsync<TrendsResponse>>(initPanel);
  const [yearlyTrendsState, setYearlyTrendsState] = useState<PanelAsync<TrendsResponse>>(initPanel);
  const [eventsState, setEventsState] = useState<PanelAsync<EventsListResponse>>(initPanel);
  const [geoState, setGeoState] = useState<PanelAsync<EventsGeoJsonResponse>>(initPanel);
  const [gridState, setGridState] = useState<PanelAsync<GridResponse>>(initPanel);

  const [selectedEvent, setSelectedEvent] = useState<{
    source: string;
    id: string;
    lon?: number;
    lat?: number;
  } | null>(null);
  const [detailState, setDetailState] = useState<PanelAsync<EventDetailResponse>>({
    data: null,
    loading: false,
    error: null,
  });

  const lastTriggerRef = useRef<HTMLElement | null>(null);
  const manualNavUntilRef = useRef<number>(0);

  const handleNavigate = useCallback((id: string) => {
    manualNavUntilRef.current = Date.now() + 1400;
    setActiveSection(id);
  }, []);

  useEffect(() => {
    const nextSearch = writeFiltersToUrl(filters);
    if (window.location.search !== nextSearch) {
      window.history.replaceState(null, "", `${window.location.pathname}${nextSearch}${window.location.hash}`);
    }
  }, [filters]);

  useEffect(() => {
    const sectionIds = ["monitoring", "klasifikasi", "distribusi-tren", "tentang-data"];
    const elements = sectionIds
      .map((id) => document.getElementById(id))
      .filter((el): el is HTMLElement => el !== null);
    if (elements.length === 0 || typeof IntersectionObserver === "undefined") return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (Date.now() < manualNavUntilRef.current) return;
        if (window.scrollY <= 24) {
          setActiveSection("monitoring");
          return;
        }
        if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 24) {
          setActiveSection("tentang-data");
          return;
        }
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio);
        if (visible[0]?.target.id) {
          setActiveSection(visible[0].target.id);
        }
      },
      { rootMargin: "-10% 0px -55% 0px", threshold: [0.1, 0.4] }
    );
    elements.forEach((el) => observer.observe(el));

    const handleScrollBounds = () => {
      if (Date.now() < manualNavUntilRef.current) return;
      if (window.scrollY <= 24) {
        setActiveSection("monitoring");
      } else if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 24) {
        setActiveSection("tentang-data");
      }
    };
    window.addEventListener("scroll", handleScrollBounds, { passive: true });
    return () => {
      observer.disconnect();
      window.removeEventListener("scroll", handleScrollBounds);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const loadFeed = () => {
      fetchFeedStatus(controller.signal)
        .then((data) => setFeedState({ data, loading: false, error: null }))
        .catch((err) => {
          if (isAbortError(err)) return;
          setFeedState({ data: null, loading: false, error: errorMessage(err) });
        });
    };
    loadFeed();
    const timer = window.setInterval(loadFeed, 60_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [reloadNonce]);

  // Abort previous requests when filters change so out-of-order responses never overwrite newer state.
  useEffect(() => {
    const controller = new AbortController();
    const sig = controller.signal;

    setSummaryState((s) => ({ ...s, loading: true, error: null }));
    setRegionsState((s) => ({ ...s, loading: true, error: null }));
    setDistState((s) => ({ ...s, loading: true, error: null }));
    setYearlyTrendsState((s) => ({ ...s, loading: true, error: null }));
    setEventsState((s) => ({ ...s, loading: true, error: null }));
    setGeoState((s) => ({ ...s, loading: true, error: null }));

    fetchSummary(filters, sig)
      .then((data) => setSummaryState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setSummaryState({ data: null, loading: false, error: errorMessage(err) });
      });

    fetchRegions(filters, sig)
      .then((data) => setRegionsState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setRegionsState({ data: null, loading: false, error: errorMessage(err) });
      });

    fetchDistributions(filters, sig)
      .then((data) => setDistState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setDistState({ data: null, loading: false, error: errorMessage(err) });
      });

    fetchTrends(filters, "year", sig)
      .then((data) => setYearlyTrendsState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setYearlyTrendsState({ data: null, loading: false, error: errorMessage(err) });
      });

    fetchEventsList(filters, 25, sig)
      .then((data) => setEventsState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setEventsState({ data: null, loading: false, error: errorMessage(err) });
      });

    fetchEventsGeoJson(filters, sig)
      .then((data) => setGeoState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setGeoState({ data: null, loading: false, error: errorMessage(err) });
      });

    return () => controller.abort();
  }, [filters, reloadNonce]);

  useEffect(() => {
    if (granularity === "year") {
      setTrendsState(yearlyTrendsState);
      return;
    }
    const controller = new AbortController();
    setTrendsState((s) => ({ ...s, loading: true, error: null }));
    fetchTrends(filters, "month", controller.signal)
      .then((data) => setTrendsState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setTrendsState({ data: null, loading: false, error: errorMessage(err) });
      });
    return () => controller.abort();
  }, [filters, granularity, yearlyTrendsState, reloadNonce]);

  useEffect(() => {
    if (layerMode !== "grid") return;
    const controller = new AbortController();
    setGridState((s) => ({ ...s, loading: true, error: null }));
    fetchGrid(filters, gridStep, controller.signal)
      .then((data) => setGridState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setGridState({ data: null, loading: false, error: errorMessage(err) });
      });
    return () => controller.abort();
  }, [filters, layerMode, gridStep, reloadNonce]);

  useEffect(() => {
    if (regionView !== "nearest") return;
    const controller = new AbortController();
    setNearestState((s) => ({ ...s, loading: true, error: null }));
    fetchNearestIslands(filters, nearestThreshold, controller.signal)
      .then((data) => setNearestState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setNearestState({ data: null, loading: false, error: errorMessage(err) });
      });
    return () => controller.abort();
  }, [filters, regionView, nearestThreshold, reloadNonce]);

  useEffect(() => {
    const controller = new AbortController();
    setClustersState((s) => ({ ...s, loading: true, error: null }));
    setFocusedCluster(null);
    fetchClusters(filters, clusterProfile, controller.signal)
      .then((data) => setClustersState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setClustersState({ data: null, loading: false, error: errorMessage(err) });
      });
    return () => controller.abort();
  }, [filters, clusterProfile, reloadNonce]);

  useEffect(() => {
    if (!selectedEvent) return;
    const controller = new AbortController();
    setDetailState({ data: null, loading: true, error: null });
    const ds = filters.mode === "replay" ? "replay" : "production";
    fetchEventDetail(selectedEvent.source, selectedEvent.id, ds, controller.signal)
      .then((data) => setDetailState({ data, loading: false, error: null }))
      .catch((err) => {
        if (!isAbortError(err)) setDetailState({ data: null, loading: false, error: errorMessage(err) });
      });
    return () => controller.abort();
  }, [selectedEvent, filters.mode, reloadNonce]);

  const handleModeChange = (mode: FeedMode) => {
    setSelectedEvent(null);
    setFilters(defaultFiltersForMode(mode));
  };

  const handleResetFilters = () => {
    setFilters(defaultFiltersForMode(filters.mode));
  };

  const handleToggleRegion = (regionGroup: string) => {
    setFilters((prev) => {
      const exists = prev.regions.includes(regionGroup);
      const nextRegions = exists
        ? prev.regions.filter((r) => r !== regionGroup)
        : [...prev.regions, regionGroup];
      return { ...prev, regions: nextRegions, page: 1 };
    });
  };

  const handleSelectEventItem = (ev: EventItem) => {
    lastTriggerRef.current = document.activeElement as HTMLElement | null;
    setSelectedEvent({
      source: ev.source,
      id: ev.source_event_id,
      lon: ev.lon,
      lat: ev.lat,
    });
  };

  const handleSelectMapEvent = useCallback((source: string, id: string, lon?: number, lat?: number) => {
    lastTriggerRef.current = document.activeElement as HTMLElement | null;
    setSelectedEvent({ source, id, lon, lat });
  }, []);

  const handleFocusCluster = useCallback((cluster: ClusterItem) => {
    setLayerMode("clusters");
    setFocusedCluster(cluster);
    document.getElementById("monitoring")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, []);

  const handleInspectClusterPeak = useCallback((cluster: ClusterItem) => {
    lastTriggerRef.current = document.activeElement as HTMLElement | null;
    setSelectedEvent({
      source: cluster.peak_source,
      id: cluster.peak_event_id,
      lon: cluster.centroid_lon,
      lat: cluster.centroid_lat,
    });
  }, []);

  const handleCloseDrawer = useCallback(() => {
    setSelectedEvent(null);
    lastTriggerRef.current?.focus();
  }, []);

  const retryAll = () => setReloadNonce((n) => n + 1);
  const isRefreshing =
    (summaryState.loading && summaryState.data !== null) ||
    (eventsState.loading && eventsState.data !== null);

  return (
    <div className="app-shell">
      <Sidebar activeSection={activeSection} onNavigate={handleNavigate} />

      <div className="main-area">
        <FeedStatusBar
          mode={filters.mode}
          status={feedState.data}
          statusError={feedState.error}
          statusLoading={feedState.loading}
          onModeChange={handleModeChange}
        />

        <main
          id="konten-utama"
          className={`content-wrap${isRefreshing ? " is-refreshing" : ""}`}
        >
          <div id="monitoring">
            <FilterBar
              filters={filters}
              onChange={setFilters}
              onReset={handleResetFilters}
            />
          </div>

          <StatCards
            data={summaryState.data}
            loading={summaryState.loading}
            error={summaryState.error}
            onRetry={retryAll}
          />

          <div className="grid-12">
            <SeismicMap
              geojson={geoState.data}
              regionsData={regionsState.data}
              gridData={gridState.data}
              clustersData={clustersState.data}
              focusedCluster={focusedCluster}
              gridStep={gridStep}
              onGridStepChange={setGridStep}
              layerMode={layerMode}
              onLayerModeChange={setLayerMode}
              selectedEvent={selectedEvent}
              onSelectEvent={handleSelectMapEvent}
              loading={geoState.loading}
              error={geoState.error}
              onRetry={retryAll}
            />
            <RecentList
              items={eventsState.data?.items || []}
              loading={eventsState.loading}
              error={eventsState.error}
              selectedId={selectedEvent?.id || null}
              onSelect={handleSelectEventItem}
              onRetry={retryAll}
              onResetFilter={handleResetFilters}
            />
          </div>

          <div className="grid-12">
            <RegionRanking
              data={regionsState.data}
              nearestData={nearestState.data}
              yearlyTrends={yearlyTrendsState.data}
              activeRegions={filters.regions}
              regionView={regionView}
              nearestThreshold={nearestThreshold}
              loading={regionsState.loading}
              nearestLoading={nearestState.loading}
              error={regionsState.error}
              nearestError={nearestState.error}
              onRegionViewChange={setRegionView}
              onNearestThresholdChange={setNearestThreshold}
              onToggleRegion={handleToggleRegion}
              onRetry={retryAll}
              onResetFilter={handleResetFilters}
            />
            <div className="col-5 stack-col">
              <DistributionsPanel
                data={distState.data}
                loading={distState.loading}
                error={distState.error}
                onRetry={retryAll}
                onResetFilter={handleResetFilters}
              />
              <TrendsPanel
                data={trendsState.data}
                granularity={granularity}
                onGranularityChange={setGranularity}
                loading={trendsState.loading}
                error={trendsState.error}
                onRetry={retryAll}
                onResetFilter={handleResetFilters}
              />
            </div>
          </div>

          <div className="grid-12">
            <ClustersPanel
              data={clustersState.data}
              profile={clusterProfile}
              onProfileChange={setClusterProfile}
              focusedClusterId={focusedCluster?.cluster_id ?? null}
              onFocusCluster={handleFocusCluster}
              onInspectPeak={handleInspectClusterPeak}
              loading={clustersState.loading}
              error={clustersState.error}
              onRetry={retryAll}
              onResetFilter={handleResetFilters}
            />
          </div>

          <div className="grid-12">
            <EventsTable
              data={eventsState.data}
              loading={eventsState.loading}
              error={eventsState.error}
              selectedId={selectedEvent?.id || null}
              onSelect={handleSelectEventItem}
              onPageChange={(page) => setFilters((prev) => ({ ...prev, page }))}
              onRetry={retryAll}
              onResetFilter={handleResetFilters}
            />
          </div>

          <div className="grid-12">
            <AboutSection />
          </div>
        </main>
      </div>

      <EventDetailDrawer
        open={Boolean(selectedEvent)}
        loading={detailState.loading}
        error={detailState.error}
        detail={detailState.data}
        onClose={handleCloseDrawer}
        onRetry={retryAll}
      />
    </div>
  );
};

export default App;
