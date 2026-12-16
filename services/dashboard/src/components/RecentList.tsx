import React from "react";
import { EventItem } from "../types";
import { fmtDepth, fmtMag, fmtPlaceId, fmtRegionNameId, fmtUtc } from "../utils/format";

export interface RecentListProps {
  items: EventItem[];
  loading: boolean;
  error: string | null;
  selectedId: string | null;
  onSelect: (ev: EventItem) => void;
  onRetry: () => void;
  onResetFilter: () => void;
}

function magColor(band: string): { bg: string; fg: string } {
  switch (band) {
    case ">=7.0":
      return { bg: "#6E1B3A", fg: "#FFFFFF" };
    case "6.0-<7.0":
      return { bg: "#C8432F", fg: "#FFFFFF" };
    case "5.0-<6.0":
      return { bg: "#E8833A", fg: "#14222B" };
    default:
      return { bg: "#F2C14E", fg: "#14222B" };
  }
}

export const RecentList: React.FC<RecentListProps> = ({
  items,
  loading,
  error,
  selectedId,
  onSelect,
  onRetry,
  onResetFilter,
}) => {
  const recent8 = items.slice(0, 8);

  return (
    <section className="panel col-4 data-panel" aria-label="Kejadian terbaru">
      <div className="panel-head">
        <h2 className="panel-title">Terbaru</h2>
        <span className="panel-sub">8 catatan teratas</span>
      </div>

      {error ? (
        <div className="state-box is-error" role="alert">
          <strong>Gagal memuat daftar terbaru.</strong>
          <span>{error}</span>
          <button type="button" className="btn" onClick={onRetry}>
            Coba lagi
          </button>
        </div>
      ) : loading && recent8.length === 0 ? (
        <div className="bar-list" aria-busy="true">
          {[0, 1, 2, 3, 4].map((i) => (
            <div key={i} className="skeleton-block" style={{ height: 48 }} />
          ))}
        </div>
      ) : recent8.length === 0 ? (
        <div className="state-box">
          <span>Tidak ada kejadian tercatat untuk filter ini.</span>
          <button type="button" className="btn" onClick={onResetFilter}>
            Reset filter
          </button>
        </div>
      ) : (
        <ul className="recent-list">
          {recent8.map((ev) => {
            const c = magColor(ev.mag_band);
            return (
              <li key={`${ev.source}:${ev.source_event_id}`}>
                <button
                  type="button"
                  className={`recent-item-btn${selectedId === ev.source_event_id ? " is-selected" : ""}`}
                  onClick={() => onSelect(ev)}
                >
                  <span className="recent-mag" style={{ background: c.bg, color: c.fg }}>
                    M {fmtMag(ev.magnitude)}
                  </span>
                  <span className="recent-info">
                    <span className="recent-place" style={{ display: "block" }}>
                      {ev.place ? fmtPlaceId(ev.place) : fmtRegionNameId(ev.region_name) || ev.region_group}
                    </span>
                    <span className="recent-meta" style={{ display: "block" }}>
                      {ev.region_group} | {fmtDepth(ev.depth_km)}
                    </span>
                    <span className="recent-meta" style={{ display: "block" }}>
                      {fmtUtc(ev.event_time_utc)}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
};
