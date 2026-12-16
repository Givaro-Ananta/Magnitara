import React from "react";
import { FeedMode, FeedStatusResponse } from "../types";
import { fmtAgeSeconds, fmtUtc } from "../utils/format";

export interface FeedStatusBarProps {
  mode: FeedMode;
  status: FeedStatusResponse | null;
  statusError: string | null;
  statusLoading: boolean;
  onModeChange: (mode: FeedMode) => void;
}

export const FeedStatusBar: React.FC<FeedStatusBarProps> = ({
  mode,
  status,
  statusError,
  statusLoading,
  onModeChange,
}) => {
  const isStale = mode === "live" && Boolean(status?.is_stale);
  const showUnknown = Boolean(statusError);

  return (
    <header>
      {mode === "replay" && (
        <div className="replay-banner" role="status" aria-live="polite">
          <span>SIMULASI: bukan data produksi. Menampilkan namespace uji replay terisolasi.</span>
          <button type="button" onClick={() => onModeChange("historis")}>
            Kembali ke data produksi
          </button>
        </div>
      )}

      <div className={`status-bar${isStale ? " is-stale" : ""}`}>
        <div className="status-left">
          <h1 className="status-title">Pemantauan &amp; Klasifikasi Gempa</h1>
          <div className="mode-group" role="group" aria-label="Pilih mode data">
            {(
              [
                { value: "live", label: "Live" },
                { value: "historis", label: "Historis" },
                { value: "replay", label: "Replay" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.value}
                type="button"
                className={`mode-btn${opt.value === "replay" ? " is-replay" : ""}${
                  mode === opt.value ? " is-active" : ""
                }`}
                aria-pressed={mode === opt.value}
                onClick={() => onModeChange(opt.value)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="status-meta" aria-live="polite">
          {statusLoading && !status && !statusError ? (
            <span>Memuat status feed...</span>
          ) : showUnknown ? (
            <span className="stale-pill" role="alert">
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <path d="M8 2L14.5 13.5H1.5L8 2Z" stroke="currentColor" strokeWidth="1.5" />
                <path d="M8 6.2V9.5M8 11.5H8.01" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
              </svg>
              Status feed tidak diketahui
            </span>
          ) : (
            <>
              <span>
                Polling sukses: <strong>{fmtUtc(status?.last_success_at_utc)}</strong>
              </span>
              <span>
                Usia data: <strong>{fmtAgeSeconds(status?.data_age_seconds)}</strong>
              </span>
              {isStale && (
                <span className="stale-pill" role="alert">
                  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                    <path d="M8 2L14.5 13.5H1.5L8 2Z" stroke="currentColor" strokeWidth="1.5" />
                    <path d="M8 6.2V9.5M8 11.5H8.01" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
                  </svg>
                  Data mungkin tertinggal
                </span>
              )}
            </>
          )}
        </div>

        <div className="status-note">
          Live berarti katalog diperbarui berkala, bukan pengukuran sensor instan.
        </div>
      </div>
    </header>
  );
};
