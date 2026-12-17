import React, { useState } from "react";
import { buildExportUrl } from "../api/client";
import { EventItem, EventsListResponse, FilterState } from "../types";
import { fmtDepth, fmtDistanceKm, fmtInt, fmtMag, fmtPlaceId, fmtRegionNameId, fmtUtc } from "../utils/format";

export interface EventsTableProps {
  filters: FilterState;
  data: EventsListResponse | null;
  loading: boolean;
  error: string | null;
  selectedId: string | null;
  onSelect: (ev: EventItem) => void;
  onPageChange: (page: number) => void;
  onRetry: () => void;
  onResetFilter: () => void;
}

function formatNearestCell(ev: EventItem): string {
  if (ev.region_group !== "Lepas pantai") {
    return ev.region_group === "Negara tetangga" ? "Negara tetangga" : "Di darat";
  }
  if (!ev.nearest_island_group || ev.nearest_island_distance_km === null) {
    return "Tidak tersedia";
  }
  return `${ev.nearest_island_group} (${fmtDistanceKm(ev.nearest_island_distance_km)})`;
}

export const EventsTable: React.FC<EventsTableProps> = ({
  filters,
  data,
  loading,
  error,
  selectedId,
  onSelect,
  onPageChange,
  onRetry,
  onResetFilter,
}) => {
  const [showNearestCol, setShowNearestCol] = useState(false);
  const items = data?.items || [];
  const total = data?.total ?? 0;
  const page = data?.page ?? 1;
  const perPage = data?.per_page ?? 25;
  const totalPages = Math.max(1, Math.ceil(total / perPage));
  const csvHref = buildExportUrl(filters, "csv");
  const geoJsonHref = buildExportUrl(filters, "geojson");

  return (
    <section className="panel col-12 data-panel" aria-label="Daftar kejadian gempa">
      <div className="panel-head">
        <div>
          <h2 className="panel-title">Daftar Kejadian</h2>
          <span className="panel-sub">
            Klik baris untuk membuka detail lengkap dan menyorot marker pada peta.
          </span>
        </div>
        <div className="btn-group" style={{ alignItems: "center" }}>
          <button
            type="button"
            className={`btn btn-chip${showNearestCol ? " is-selected" : ""}`}
            aria-pressed={showNearestCol}
            onClick={() => setShowNearestCol((prev) => !prev)}
          >
            Kolom pulau terdekat
          </button>
          {total > 0 && (
            <>
              <a
                className="btn btn-chip export-link-btn"
                href={csvHref}
                download
                aria-label={`Unduh ${fmtInt(total)} kejadian terfilter dalam format CSV`}
              >
                Unduh CSV
              </a>
              <a
                className="btn btn-chip export-link-btn"
                href={geoJsonHref}
                download
                aria-label={`Unduh ${fmtInt(total)} kejadian terfilter dalam format GeoJSON`}
              >
                Unduh GeoJSON
              </a>
            </>
          )}
          {data && <span className="panel-sub">Total: {fmtInt(total)} kejadian</span>}
        </div>
      </div>

      {error ? (
        <div className="state-box is-error" role="alert">
          <strong>Gagal memuat daftar kejadian.</strong>
          <span>{error}</span>
          <button type="button" className="btn" onClick={onRetry}>
            Coba lagi
          </button>
        </div>
      ) : loading && items.length === 0 ? (
        <div className="bar-list" aria-busy="true">
          {[0, 1, 2, 3, 4].map((i) => (
            <div key={i} className="skeleton-block" style={{ height: 38 }} />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="state-box">
          <span>Tidak ada kejadian tercatat untuk filter ini.</span>
          <button type="button" className="btn" onClick={onResetFilter}>
            Reset filter
          </button>
        </div>
      ) : (
        <>
          <div className="data-table-wrap desktop-events-table">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Waktu (UTC)</th>
                  <th className="num">Magnitudo</th>
                  <th className="num">Kedalaman</th>
                  <th>Kategori wilayah</th>
                  {showNearestCol && <th>Pulau terdekat (laut)</th>}
                  <th>Lokasi Kejadian</th>
                </tr>
              </thead>
              <tbody>
                {items.map((ev) => (
                  <tr
                    key={`${ev.source}:${ev.source_event_id}`}
                    className={`clickable-row${selectedId === ev.source_event_id ? " is-active-filter" : ""}`}
                    onClick={() => onSelect(ev)}
                  >
                    <td>
                      <button
                        type="button"
                        className="row-action-btn"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelect(ev);
                        }}
                      >
                        {fmtUtc(ev.event_time_utc)}
                      </button>
                    </td>
                    <td className="num">
                      <strong>M {fmtMag(ev.magnitude)}</strong>{" "}
                      <span style={{ color: "var(--muted)" }}>{ev.magnitude_type || ""}</span>
                    </td>
                    <td className="num">
                      {fmtDepth(ev.depth_km)}
                      {ev.is_depth_extreme && (
                        <span className="flag-badge" style={{ marginLeft: 6 }}>
                          Ekstrem
                        </span>
                      )}
                    </td>
                    <td>
                      {ev.region_group}
                      {ev.region_name && ev.region_name !== ev.region_group
                        ? ` (${fmtRegionNameId(ev.region_name)})`
                        : ""}
                    </td>
                    {showNearestCol && (
                      <td style={{ color: ev.region_group === "Lepas pantai" ? "var(--ink)" : "var(--muted)" }}>
                        {formatNearestCell(ev)}
                      </td>
                    )}
                    <td>{fmtPlaceId(ev.place)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="mobile-event-cards">
            {items.map((ev) => (
              <button
                key={`m-${ev.source}:${ev.source_event_id}`}
                type="button"
                className="mobile-event-card"
                onClick={() => onSelect(ev)}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8, fontSize: "0.9375rem" }}>
                  <strong>
                    M {fmtMag(ev.magnitude)} {ev.magnitude_type || ""}
                  </strong>
                  <span style={{ color: "var(--muted)", fontSize: "0.875rem" }}>{ev.region_group}</span>
                </div>
                <div style={{ fontSize: "0.9375rem", fontWeight: 500 }}>
                  {ev.place ? fmtPlaceId(ev.place) : fmtRegionNameId(ev.region_name) || "Tidak tersedia"}
                </div>
                <div style={{ fontSize: "0.875rem", color: "var(--muted)" }}>
                  {fmtUtc(ev.event_time_utc)} | {fmtDepth(ev.depth_km)}
                </div>
                {showNearestCol && ev.region_group === "Lepas pantai" && (
                  <div style={{ fontSize: "0.875rem", color: "var(--primary)", fontWeight: 500 }}>
                    Pulau terdekat (laut): {formatNearestCell(ev)}
                  </div>
                )}
              </button>
            ))}
          </div>

          <div className="pagination-bar">
            <span>
              Halaman {fmtInt(page)} dari {fmtInt(totalPages)} ({fmtInt(total)} kejadian)
            </span>
            <div className="btn-group">
              <button
                type="button"
                className="btn"
                disabled={page <= 1}
                onClick={() => onPageChange(page - 1)}
              >
                Sebelumnya
              </button>
              <button
                type="button"
                className="btn"
                disabled={page >= totalPages}
                onClick={() => onPageChange(page + 1)}
              >
                Berikutnya
              </button>
            </div>
          </div>
        </>
      )}
    </section>
  );
};
