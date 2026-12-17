import React, { useState } from "react";
import { ClusterItem, ClusterProfileKey, ClustersResponse } from "../types";
import { fmtDateUtc, fmtDepth, fmtDistanceKm, fmtInt, fmtMag, fmtPct, fmtPlaceId } from "../utils/format";

export interface ClustersPanelProps {
  data: ClustersResponse | null;
  profile: ClusterProfileKey;
  onProfileChange: (profile: ClusterProfileKey) => void;
  focusedClusterId: number | null;
  onFocusCluster: (cluster: ClusterItem) => void;
  onInspectPeak: (cluster: ClusterItem) => void;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onResetFilter: () => void;
}

const PROFILE_OPTIONS: ReadonlyArray<{ key: ClusterProfileKey; label: string }> = [
  { key: "tight", label: "Ketat (35 km / 7 hari)" },
  { key: "standard", label: "Standar (50 km / 14 hari)" },
  { key: "broad", label: "Luas (75 km / 30 hari)" },
];

export const ClustersPanel: React.FC<ClustersPanelProps> = ({
  data,
  profile,
  onProfileChange,
  focusedClusterId,
  onFocusCluster,
  onInspectPeak,
  loading,
  error,
  onRetry,
  onResetFilter,
}) => {
  const [showAllRows, setShowAllRows] = useState(false);

  const clusters = data?.clusters || [];
  const visibleClusters = showAllRows ? clusters : clusters.slice(0, 10);
  const selectedProfile = data?.selected_profile;
  const availableProfiles = data?.available_profiles || [];

  return (
    <section
      id="klaster-st-dbscan"
      className="panel col-12 data-panel"
      aria-label="Eksperimen klaster spasial-temporal ST-DBSCAN"
    >
      <div className="panel-head">
        <div>
          <h2 className="panel-title">Eksperimen Klaster Spasial-Temporal (ST-DBSCAN)</h2>
          <span className="panel-sub">
            Pengelompokan eksploratif sekuens gempa tercatat (Haversine km dan jendela hari, PRD 3.3).
          </span>
        </div>

        <div className="btn-group" role="group" aria-label="Pilih profil parameter ST-DBSCAN">
          {PROFILE_OPTIONS.map((opt) => (
            <button
              key={opt.key}
              type="button"
              className={`btn btn-chip${profile === opt.key ? " is-selected" : ""}`}
              aria-pressed={profile === opt.key}
              onClick={() => {
                setShowAllRows(false);
                onProfileChange(opt.key);
              }}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      {error ? (
        <div className="state-box is-error" role="alert">
          <strong>Gagal memuat hasil klaster ST-DBSCAN.</strong>
          <span>{error}</span>
          <button type="button" className="btn" onClick={onRetry}>
            Coba lagi
          </button>
        </div>
      ) : loading && !data ? (
        <div className="bar-list" aria-busy="true">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="skeleton-block" style={{ height: 34 }} />
          ))}
        </div>
      ) : data && data.total_filtered_events === 0 ? (
        <div className="state-box">
          <span>Tidak ada kejadian pada filter aktif untuk dianalisis klaster ST-DBSCAN.</span>
          <button type="button" className="btn" onClick={onResetFilter}>
            Reset filter
          </button>
        </div>
      ) : data ? (
        <>
          <div className="cluster-summary-grid" aria-label="Ringkasan rekonsiliasi ST-DBSCAN">
            <div className="cluster-summary-box">
              <span className="stat-label">Klaster aktif pada filter</span>
              <strong className="cluster-summary-val">{fmtInt(data.active_cluster_count)}</strong>
              <span className="stat-meta">
                {selectedProfile
                  ? `eps ${fmtInt(selectedProfile.eps_km)} km, ${fmtInt(selectedProfile.eps_days)} hari, min ${fmtInt(selectedProfile.min_samples)}`
                  : "Profil aktif"}
              </span>
            </div>

            <div className="cluster-summary-box">
              <span className="stat-label">Kejadian dalam klaster</span>
              <strong className="cluster-summary-val">
                {fmtInt(data.clustered_events)} ({fmtPct(data.clustered_pct)})
              </strong>
              <span className="stat-meta">
                dari {fmtInt(data.total_filtered_events)} kejadian filter aktif
              </span>
            </div>

            <div className="cluster-summary-box">
              <span className="stat-label">Kejadian tunggal / noise</span>
              <strong className="cluster-summary-val">
                {fmtInt(data.noise_events)} ({fmtPct(100 - data.clustered_pct)})
              </strong>
              <span className="stat-meta">
                Rekonsiliasi: {data.reconciled ? "Cocok (100%)" : "Perlu periksa"}
              </span>
            </div>

            <div className="cluster-summary-box">
              <span className="stat-label">Sensitivitas katalog penuh</span>
              <div className="cluster-sensitivity-inline">
                {availableProfiles.map((p) => (
                  <span
                    key={p.profile_key}
                    className={`cluster-sens-item${p.profile_key === data.profile_key ? " is-current" : ""}`}
                  >
                    {p.profile_key === "tight"
                      ? "Ketat"
                      : p.profile_key === "broad"
                        ? "Luas"
                        : "Standar"}
                    : <strong>{fmtInt(p.cluster_count)}</strong> ({fmtPct(p.clustered_pct)})
                  </span>
                ))}
              </div>
            </div>
          </div>

          {clusters.length === 0 ? (
            <div className="state-box">
              <span>
                Tidak ada klaster yang terbentuk pada kombinasi filter dan profil ini (seluruh{" "}
                {fmtInt(data.total_filtered_events)} kejadian berada di luar kepadatan minimum).
              </span>
            </div>
          ) : (
            <>
              <div className="data-table-wrap desktop-events-table">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Rentang Waktu (UTC)</th>
                      <th className="num">Kejadian</th>
                      <th className="num">Durasi</th>
                      <th className="num">M Maks</th>
                      <th className="num">Radius</th>
                      <th>Dominan Wilayah</th>
                      <th>Lokasi Puncak</th>
                      <th>Aksi</th>
                    </tr>
                  </thead>
                  <tbody>
                    {visibleClusters.map((c) => {
                      const isFocused = focusedClusterId === c.cluster_id;
                      const regionLabel =
                        c.dominant_region_group === "Lepas pantai" && c.dominant_nearest_island
                          ? `Lepas pantai (dekat ${c.dominant_nearest_island})`
                          : c.dominant_region_group;
                      const partialCount =
                        c.matched_event_count !== c.event_count
                          ? `${fmtInt(c.matched_event_count)} / ${fmtInt(c.event_count)}`
                          : fmtInt(c.event_count);

                      return (
                        <tr
                          key={c.cluster_id}
                          className={`clickable-row${isFocused ? " is-active-filter" : ""}`}
                          onClick={() => onFocusCluster(c)}
                        >
                          <td>{c.rank}</td>
                          <td>
                            {fmtDateUtc(c.start_time_utc)} s.d. {fmtDateUtc(c.end_time_utc)}
                          </td>
                          <td className="num">
                            <strong>{partialCount}</strong>
                          </td>
                          <td className="num" style={{ whiteSpace: "nowrap" }}>
                            {fmtMag(c.duration_days)} hr
                          </td>
                          <td className="num" style={{ whiteSpace: "nowrap" }}>
                            <strong>M {fmtMag(c.max_magnitude)}</strong>
                          </td>
                          <td className="num" style={{ whiteSpace: "nowrap" }}>
                            {fmtDistanceKm(c.radius_km)}
                          </td>
                          <td>{regionLabel}</td>
                          <td>{c.peak_place ? fmtPlaceId(c.peak_place) : "Tidak tersedia"}</td>
                          <td onClick={(e) => e.stopPropagation()} style={{ whiteSpace: "nowrap" }}>
                            <div className="cluster-row-actions">
                              <button
                                type="button"
                                className="btn btn-chip"
                                onClick={() => onFocusCluster(c)}
                              >
                                Peta
                              </button>
                              <button
                                type="button"
                                className="btn btn-chip"
                                aria-label={`Detail puncak klaster ${c.rank}`}
                                onClick={() => onInspectPeak(c)}
                              >
                                Detail
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="mobile-event-cards" aria-label="Daftar klaster ST-DBSCAN">
                {visibleClusters.map((c) => {
                  const regionLabel =
                    c.dominant_region_group === "Lepas pantai" && c.dominant_nearest_island
                      ? `Lepas pantai (dekat ${c.dominant_nearest_island})`
                      : c.dominant_region_group;
                  return (
                    <div
                      key={c.cluster_id}
                      className={`mobile-event-card${focusedClusterId === c.cluster_id ? " is-selected" : ""}`}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                        <strong>
                          #{c.rank} · {fmtInt(c.matched_event_count)} kejadian (M {fmtMag(c.max_magnitude)})
                        </strong>
                        <span className="recent-meta">{fmtMag(c.duration_days)} hr</span>
                      </div>
                      <div className="recent-place">
                        {c.peak_place ? fmtPlaceId(c.peak_place) : regionLabel}
                      </div>
                      <div className="recent-meta">
                        {fmtDateUtc(c.start_time_utc)} s.d. {fmtDateUtc(c.end_time_utc)} ·{" "}
                        {regionLabel} · Kedalaman median {fmtDepth(c.median_depth_km)}
                      </div>
                      <div className="cluster-row-actions" style={{ marginTop: 6 }}>
                        <button
                          type="button"
                          className="btn btn-chip"
                          onClick={() => onFocusCluster(c)}
                        >
                          Sorot di peta
                        </button>
                        <button
                          type="button"
                          className="btn btn-chip"
                          onClick={() => onInspectPeak(c)}
                        >
                          Detail puncak
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>

              {clusters.length > 10 && (
                <div className="pagination-bar">
                  <span>
                    Menampilkan {fmtInt(visibleClusters.length)} dari {fmtInt(clusters.length)}{" "}
                    klaster pada jendela aktif
                  </span>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setShowAllRows((prev) => !prev)}
                  >
                    {showAllRows ? "Ringkas (10 teratas)" : `Tampilkan semua (${fmtInt(clusters.length)})`}
                  </button>
                </div>
              )}
            </>
          )}

          <div className="map-note" style={{ marginTop: 12 }}>
            {data.disclaimer}
          </div>
        </>
      ) : null}
    </section>
  );
};
