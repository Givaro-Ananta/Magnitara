import React from "react";
import {
  NON_LAND_REGION_GROUPS,
  NearestDistanceThreshold,
  NearestIslandsResponse,
  RegionViewMode,
  RegionsResponse,
  TrendsResponse,
} from "../types";
import { fmtDistanceKm, fmtInt, fmtPct } from "../utils/format";

export interface RegionRankingProps {
  data: RegionsResponse | null;
  nearestData: NearestIslandsResponse | null;
  yearlyTrends: TrendsResponse | null;
  activeRegions: string[];
  regionView: RegionViewMode;
  nearestThreshold: NearestDistanceThreshold;
  loading: boolean;
  nearestLoading: boolean;
  error: string | null;
  nearestError: string | null;
  onRegionViewChange: (mode: RegionViewMode) => void;
  onNearestThresholdChange: (threshold: NearestDistanceThreshold) => void;
  onToggleRegion: (regionGroup: string) => void;
  onRetry: () => void;
  onResetFilter: () => void;
}

const THRESHOLD_OPTIONS: Array<{ value: NearestDistanceThreshold; label: string }> = [
  { value: 50, label: "<= 50 km" },
  { value: 100, label: "<= 100 km" },
  { value: 200, label: "<= 200 km" },
  { value: "all", label: "Semua jarak" },
];

const Sparkline: React.FC<{ values: number[]; label: string }> = ({ values, label }) => {
  if (values.length === 0) {
    return <span style={{ color: "var(--muted)", fontSize: "0.875rem" }}>Tidak tersedia</span>;
  }
  const max = Math.max(...values, 1);
  const w = 88;
  const h = 22;
  const stepX = values.length > 1 ? w / (values.length - 1) : w;
  const points = values
    .map((v, idx) => {
      const x = (idx * stepX).toFixed(1);
      const y = (h - 2 - ((v / max) * (h - 4))).toFixed(1);
      return `${x},${y}`;
    })
    .join(" ");

  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={label}>
      <polyline
        fill="none"
        stroke="#7A4B2A"
        strokeWidth="1.75"
        strokeLinejoin="round"
        strokeLinecap="round"
        points={points}
      />
    </svg>
  );
};

export const RegionRanking: React.FC<RegionRankingProps> = ({
  data,
  nearestData,
  yearlyTrends,
  activeRegions,
  regionView,
  nearestThreshold,
  loading,
  nearestLoading,
  error,
  nearestError,
  onRegionViewChange,
  onNearestThresholdChange,
  onToggleRegion,
  onRetry,
  onResetFilter,
}) => {
  const sparkFor = (grp: string): number[] => {
    if (!yearlyTrends) return [];
    return yearlyTrends.series.map((s) => s.by_region[grp] ?? 0);
  };

  const countByCat = new Map<string, { count: number; pct: number }>();
  for (const row of data?.categories || []) {
    countByCat.set(row.region_group, { count: row.count, pct: row.proportion_pct });
  }

  const total = data?.total_events ?? 0;
  const idnSubtotal = data?.indonesia_mainland.total ?? 0;
  const idnSubtotalPct = total > 0 ? (idnSubtotal * 100) / total : 0;

  return (
    <section id="klasifikasi" className="panel col-7 data-panel" aria-label="Peringkat wilayah">
      <div className="panel-head">
        <div>
          <h2 className="panel-title">
            {regionView === "land"
              ? "Klasifikasi & Peringkat Wilayah"
              : "Analisis Pulau Terdekat (Episenter Lepas Pantai)"}
          </h2>
          <span className="panel-sub">
            {regionView === "land"
              ? activeRegions.length > 0
                ? `Total dan persentase hanya mencakup ${activeRegions.length} kategori terpilih.`
                : "Klik baris untuk menyaring wilayah. 10 kategori direkonsiliasi ke total kejadian unik."
              : "Kedekatan geodetik (WGS84) episenter Lepas pantai terhadap garis pantai GADM v4.1 Indonesia."}
          </span>
        </div>

        <div className="btn-group" role="group" aria-label="Tampilan analisis wilayah">
          <button
            type="button"
            className={`btn btn-chip${regionView === "land" ? " is-selected" : ""}`}
            aria-pressed={regionView === "land"}
            onClick={() => onRegionViewChange("land")}
          >
            Klasifikasi Daratan
          </button>
          <button
            type="button"
            className={`btn btn-chip${regionView === "nearest" ? " is-selected" : ""}`}
            aria-pressed={regionView === "nearest"}
            onClick={() => onRegionViewChange("nearest")}
          >
            Pulau Terdekat (Laut)
          </button>
        </div>
      </div>

      {regionView === "nearest" ? (
        <>
          <div className="nearest-controls">
            <div className="btn-group" role="group" aria-label="Ambang jarak geodetik pulau terdekat">
              {THRESHOLD_OPTIONS.map((opt) => (
                <button
                  key={String(opt.value)}
                  type="button"
                  className={`btn btn-chip${nearestThreshold === opt.value ? " is-selected" : ""}`}
                  aria-pressed={nearestThreshold === opt.value}
                  onClick={() => onNearestThresholdChange(opt.value)}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            {nearestData && (
              <span className="panel-sub">
                Rekonsiliasi: {nearestData.reconciled ? "Cocok" : "Perlu cek"} (
                {fmtInt(nearestData.total_offshore_events)} lepas pantai)
              </span>
            )}
          </div>

          {nearestError ? (
            <div className="state-box is-error" role="alert">
              <strong>Gagal memuat analisis pulau terdekat.</strong>
              <span>{nearestError}</span>
              <button type="button" className="btn" onClick={onRetry}>
                Coba lagi
              </button>
            </div>
          ) : nearestLoading && !nearestData ? (
            <div className="bar-list" aria-busy="true">
              {[0, 1, 2, 3, 4, 5].map((i) => (
                <div key={i} className="skeleton-block" style={{ height: 34 }} />
              ))}
            </div>
          ) : nearestData && nearestData.total_offshore_events === 0 ? (
            <div className="state-box">
              <span>
                Tidak ada episenter Lepas pantai pada filter aktif (filter wilayah kemungkinan hanya
                memilih kategori daratan).
              </span>
              <button type="button" className="btn" onClick={onResetFilter}>
                Reset filter
              </button>
            </div>
          ) : nearestData ? (
            <>
              <div className="data-table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th style={{ width: 64 }}>Peringkat</th>
                      <th>Pulau Terdekat (Laut)</th>
                      <th className="num">Jumlah</th>
                      <th className="num">% dr lepas pantai</th>
                      <th className="num">Jarak median</th>
                      <th className="num">Terdekat</th>
                    </tr>
                  </thead>
                  <tbody>
                    {nearestData.groups.map((row) => (
                      <tr key={row.island_group}>
                        <td>{row.rank}</td>
                        <td>{row.island_group}</td>
                        <td className="num">{fmtInt(row.offshore_near_count)}</td>
                        <td className="num">{fmtPct(row.pct_of_offshore)}</td>
                        <td className="num" style={{ whiteSpace: "nowrap" }}>
                          {row.median_distance_km !== null ? fmtDistanceKm(row.median_distance_km) : "-"}
                        </td>
                        <td className="num" style={{ whiteSpace: "nowrap" }}>
                          {row.min_distance_km !== null ? fmtDistanceKm(row.min_distance_km) : "-"}
                        </td>
                      </tr>
                    ))}

                    {nearestData.threshold_km !== null && (
                      <>
                        <tr className="subtotal-row">
                          <td aria-label="Tanpa nomor peringkat" />
                          <td>Subtotal dalam ambang &lt;= {fmtInt(nearestData.threshold_km)} km</td>
                          <td className="num">{fmtInt(nearestData.within_threshold_count)}</td>
                          <td className="num">{fmtPct(nearestData.within_threshold_pct_of_offshore)}</td>
                          <td />
                          <td />
                        </tr>
                        <tr>
                          <td aria-label="Kategori lepas pantai jauh" />
                          <td>Lepas pantai jauh (&gt; {fmtInt(nearestData.threshold_km)} km)</td>
                          <td className="num">{fmtInt(nearestData.beyond_threshold_count)}</td>
                          <td className="num">{fmtPct(nearestData.beyond_threshold_pct_of_offshore)}</td>
                          <td />
                          <td />
                        </tr>
                      </>
                    )}

                    <tr className="total-row">
                      <td />
                      <td>Total Lepas Pantai</td>
                      <td className="num">{fmtInt(nearestData.total_offshore_events)}</td>
                      <td className="num">100,0%</td>
                      <td className="num" style={{ whiteSpace: "nowrap" }}>
                        {nearestData.offshore_median_distance_km !== null
                          ? fmtDistanceKm(nearestData.offshore_median_distance_km)
                          : "-"}
                      </td>
                      <td className="num" style={{ whiteSpace: "nowrap" }}>
                        {nearestData.offshore_min_distance_km !== null
                          ? fmtDistanceKm(nearestData.offshore_min_distance_km)
                          : "-"}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <p className="map-note" style={{ marginTop: 12, marginBottom: 0 }}>
                {nearestData.disclaimer}
              </p>
            </>
          ) : null}
        </>
      ) : (
        <>
          {data && (
            <div style={{ marginBottom: 10 }}>
              <span className="panel-sub">
                Rekonsiliasi: {data.reconciled ? "Cocok" : "Perlu cek"} ({fmtInt(total)})
              </span>
            </div>
          )}

          {error ? (
        <div className="state-box is-error" role="alert">
          <strong>Gagal memuat peringkat wilayah.</strong>
          <span>{error}</span>
          <button type="button" className="btn" onClick={onRetry}>
            Coba lagi
          </button>
        </div>
      ) : loading && !data ? (
        <div className="bar-list" aria-busy="true">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="skeleton-block" style={{ height: 34 }} />
          ))}
        </div>
      ) : data && total === 0 ? (
        <div className="state-box">
          <span>Tidak ada kejadian tercatat untuk filter ini.</span>
          <button type="button" className="btn" onClick={onResetFilter}>
            Reset filter
          </button>
        </div>
      ) : data ? (
        <>
          <div className="data-table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th style={{ width: 64 }}>Peringkat</th>
                  <th>Kelompok</th>
                  <th className="num">Jumlah</th>
                  <th className="num">% dari total</th>
                  <th>Tren per tahun</th>
                </tr>
              </thead>
              <tbody>
                {data.indonesia_mainland.ranking.map((row, idx) => {
                  const selected = activeRegions.includes(row.region_group);
                  return (
                    <tr
                      key={row.region_group}
                      className={`clickable-row${selected ? " is-active-filter" : ""}`}
                      onClick={() => onToggleRegion(row.region_group)}
                    >
                      <td>{idx + 1}</td>
                      <td>
                        <button
                          type="button"
                          className="row-action-btn"
                          aria-pressed={selected}
                          onClick={(e) => {
                            e.stopPropagation();
                            onToggleRegion(row.region_group);
                          }}
                        >
                          {row.region_group}
                        </button>
                      </td>
                      <td className="num">{fmtInt(row.count)}</td>
                      <td className="num">{fmtPct(row.pct_of_all_catalog)}</td>
                      <td>
                        <Sparkline
                          values={sparkFor(row.region_group)}
                          label={`Tren tahunan ${row.region_group}`}
                        />
                      </td>
                    </tr>
                  );
                })}

                <tr className="subtotal-row">
                  <td aria-label="Tanpa nomor peringkat" />
                  <td>Subtotal daratan Indonesia</td>
                  <td className="num">{fmtInt(idnSubtotal)}</td>
                  <td className="num">{fmtPct(idnSubtotalPct)}</td>
                  <td />
                </tr>

                {NON_LAND_REGION_GROUPS.map((grp) => {
                  const info = countByCat.get(grp) || { count: 0, pct: 0 };
                  const selected = activeRegions.includes(grp);
                  return (
                    <tr
                      key={grp}
                      className={`clickable-row${selected ? " is-active-filter" : ""}`}
                      onClick={() => onToggleRegion(grp)}
                    >
                      <td aria-label="Kategori non-daratan tanpa peringkat" />
                      <td>
                        <button
                          type="button"
                          className="row-action-btn"
                          aria-pressed={selected}
                          onClick={(e) => {
                            e.stopPropagation();
                            onToggleRegion(grp);
                          }}
                        >
                          {grp}
                        </button>
                      </td>
                      <td className="num">{fmtInt(info.count)}</td>
                      <td className="num">{fmtPct(info.pct)}</td>
                      <td>
                        <Sparkline values={sparkFor(grp)} label={`Tren tahunan ${grp}`} />
                      </td>
                    </tr>
                  );
                })}

                <tr className="total-row">
                  <td />
                  <td>Total</td>
                  <td className="num">{fmtInt(total)}</td>
                  <td className="num">100,0%</td>
                  <td />
                </tr>
              </tbody>
            </table>
          </div>

          <p className="map-note" style={{ marginTop: 12, marginBottom: 0 }}>
            Banyak gempa tektonik Indonesia terjadi di zona subduksi laut, sehingga dominasi Lepas pantai wajar. Peringkat pulau hanya mewakili episenter daratan.
          </p>
        </>
      ) : null}
        </>
      )}
    </section>
  );
};
