import React, { useEffect, useRef } from "react";
import { EventDetailResponse } from "../types";
import { depthBandLabel, fmtCoords, fmtDepth, fmtDistanceKm, fmtMag, fmtPlaceId, fmtRegionNameId, fmtUtc } from "../utils/format";

export interface EventDetailDrawerProps {
  open: boolean;
  loading: boolean;
  error: string | null;
  detail: EventDetailResponse | null;
  onClose: () => void;
  onRetry: () => void;
}

export const EventDetailDrawer: React.FC<EventDetailDrawerProps> = ({
  open,
  loading,
  error,
  detail,
  onClose,
  onRetry,
}) => {
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!open) return;
    closeBtnRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const ev = detail?.event;
  const attrs = ev?.source_attributes || {};
  const place = typeof attrs.place === "string" && attrs.place ? fmtPlaceId(attrs.place) : "Tidak tersedia";
  const reviewStatus = typeof attrs.status === "string" && attrs.status ? attrs.status : "Tidak tersedia";

  return (
    <div
      className="drawer-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Detail kejadian gempa"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="drawer-panel">
        <div className="drawer-head">
          <div>
            <h2 className="panel-title">Detail Kejadian</h2>
            <span className="panel-sub">{ev ? ev.source_event_id : "Memuat..."}</span>
          </div>
          <button ref={closeBtnRef} type="button" className="btn" onClick={onClose}>
            Tutup
          </button>
        </div>

        {loading && !detail ? (
          <div className="bar-list" aria-busy="true">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <div key={i} className="skeleton-block" style={{ height: 22 }} />
            ))}
          </div>
        ) : error ? (
          <div className="state-box is-error" role="alert">
            <strong>Gagal memuat detail kejadian.</strong>
            <span>{error}</span>
            <button type="button" className="btn" onClick={onRetry}>
              Coba lagi
            </button>
          </div>
        ) : ev ? (
          <>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
              {ev.is_depth_extreme && <span className="flag-badge">Kedalaman ekstrem</span>}
              {!ev.is_active && <span className="flag-badge">Dihapus sumber</span>}
              {ev.is_active && !ev.filter_eligible && (
                <span className="flag-badge">Tidak lagi memenuhi filter</span>
              )}
            </div>

            <dl className="detail-dl">
              <dt>Event ID</dt>
              <dd>{ev.source_event_id}</dd>

              <dt>Waktu kejadian</dt>
              <dd>{fmtUtc(ev.event_time_utc)}</dd>

              <dt>Magnitudo</dt>
              <dd>
                {ev.magnitude !== null ? `M ${fmtMag(ev.magnitude)}` : "Tidak tersedia"}
                {ev.magnitude_type ? ` (${ev.magnitude_type})` : ""}
              </dd>

              <dt>Kedalaman</dt>
              <dd>
                {fmtDepth(ev.depth_km)} ({depthBandLabel(ev.depth_band)})
              </dd>

              <dt>Koordinat</dt>
              <dd>{fmtCoords(ev.lat, ev.lon, 4)}</dd>

              <dt>Kategori wilayah</dt>
              <dd>
                {ev.region_group}
                {ev.region_name && ev.region_name !== ev.region_group
                  ? ` (${fmtRegionNameId(ev.region_name)})`
                  : ""}
              </dd>

              {ev.region_group === "Lepas pantai" &&
                ev.nearest_island_group &&
                ev.nearest_island_distance_km !== null && (
                  <>
                    <dt>Pulau terdekat (laut)</dt>
                    <dd>
                      {ev.nearest_island_group}
                      {ev.nearest_island_name ? ` (${fmtRegionNameId(ev.nearest_island_name)})` : ""},{" "}
                      {fmtDistanceKm(ev.nearest_island_distance_km)} dari garis pantai Indonesia
                      <div style={{ fontSize: "0.8125rem", color: "var(--muted)", marginTop: 2 }}>
                        Status tetap Lepas pantai (bukan gempa daratan).
                      </div>
                    </dd>
                  </>
                )}

              <dt>Lokasi kejadian</dt>
              <dd>{place}</dd>

              <dt>Status tinjauan</dt>
              <dd>{reviewStatus}</dd>

              <dt>Sumber &amp; mode</dt>
              <dd>
                {ev.source} ({ev.mode})
              </dd>

              <dt>Revisi terakhir</dt>
              <dd>{fmtUtc(ev.source_updated_at)}</dd>

              <dt>Referensi poligon</dt>
              <dd>
                {ev.reference_version} / {ev.rules_version}
              </dd>

              <dt>Tautan sumber</dt>
              <dd>
                {ev.source_url ? (
                  <a
                    href={ev.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="drawer-ext-link"
                  >
                    Buka halaman USGS
                  </a>
                ) : (
                  "Tidak tersedia"
                )}
              </dd>
            </dl>

            <div>
              <h3 style={{ fontSize: "0.875rem", marginBottom: 8 }}>
                Riwayat Revisi ({detail?.revisions.length ?? 0})
              </h3>
              {detail && detail.revisions.length > 0 ? (
                <div className="data-table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Revisi sumber (UTC)</th>
                        <th className="num">M</th>
                        <th className="num">Kedalaman</th>
                        <th>Mode</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.revisions.map((rev) => (
                        <tr key={rev.revision_id}>
                          <td>{fmtUtc(rev.source_updated_at)}</td>
                          <td className="num">{fmtMag(rev.magnitude)}</td>
                          <td className="num">{fmtDepth(rev.depth_km)}</td>
                          <td>{rev.mode}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="panel-sub">Tidak ada riwayat revisi tambahan.</p>
              )}
            </div>
          </>
        ) : null}
      </div>
    </div>
  );
};
