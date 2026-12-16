import React from "react";
import { SummaryResponse } from "../types";
import { fmtDepth, fmtInt, fmtMag, fmtPct, fmtUtc } from "../utils/format";

export interface StatCardsProps {
  data: SummaryResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export const StatCards: React.FC<StatCardsProps> = ({ data, loading, error, onRetry }) => {
  if (error) {
    return (
      <div className="panel data-panel">
        <div className="state-box is-error" role="alert">
          <strong>Gagal memuat ringkasan statistik.</strong>
          <span>{error}</span>
          <button type="button" className="btn" onClick={onRetry}>
            Coba lagi
          </button>
        </div>
      </div>
    );
  }

  if (loading && !data) {
    return (
      <div className="stats-grid data-panel" aria-busy="true" aria-label="Memuat ringkasan statistik">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="stat-card">
            <div className="skeleton-block" style={{ width: "55%", height: 14 }} />
            <div className="skeleton-block" style={{ width: "70%", height: 32 }} />
            <div className="skeleton-block" style={{ width: "80%", height: 14 }} />
          </div>
        ))}
      </div>
    );
  }

  const total = data?.total_events ?? 0;
  const offshorePct =
    data && total > 0 ? (data.offshore_events * 100) / total : null;

  return (
    <section className="stats-grid data-panel" aria-label="Statistik ringkas gempa">
      <article className="stat-card">
        <span className="stat-label">Kejadian unik</span>
        <span className="stat-value">{data ? fmtInt(data.total_events) : "Tidak tersedia"}</span>
        <span className="stat-meta">
          Daratan Indonesia: {data ? fmtInt(data.indonesia_mainland_events) : "Tidak tersedia"}
        </span>
      </article>

      <article className="stat-card">
        <span className="stat-label">Magnitudo maksimum</span>
        <span className="stat-value">
          {data && data.max_magnitude !== null ? `M ${fmtMag(data.max_magnitude)}` : "Tidak tersedia"}
        </span>
        <span className="stat-meta">
          {data?.max_magnitude_time_utc ? fmtUtc(data.max_magnitude_time_utc) : "Tidak ada kejadian pada filter ini"}
        </span>
      </article>

      <article className="stat-card">
        <span className="stat-label">Kedalaman median</span>
        <span className="stat-value">{data ? fmtDepth(data.median_depth_km) : "Tidak tersedia"}</span>
        <span className="stat-meta">
          {data && data.min_depth_km !== null && data.max_depth_km !== null
            ? `Rentang ${fmtDepth(data.min_depth_km)} hingga ${fmtDepth(data.max_depth_km)} (kosong: ${fmtInt(
                data.null_depth_count
              )})`
            : `Nilai kosong: ${data ? fmtInt(data.null_depth_count) : "Tidak tersedia"}`}
        </span>
      </article>

      <article className="stat-card">
        <span className="stat-label">Proporsi lepas pantai</span>
        <span className="stat-value">{offshorePct !== null ? fmtPct(offshorePct) : "Tidak tersedia"}</span>
        <span className="stat-meta">
          {data
            ? `${fmtInt(data.offshore_events)} lepas pantai, ${fmtInt(data.neighbor_events)} negara tetangga`
            : "Tidak tersedia"}
        </span>
      </article>
    </section>
  );
};
