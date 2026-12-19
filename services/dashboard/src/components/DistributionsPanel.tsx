import React, { useState } from "react";
import { DistributionsResponse, MAG_BAND_OPTIONS } from "../types";
import { depthBandLabel, fmtInt, fmtPct, magBandLabel } from "../utils/format";

export interface DistributionsPanelProps {
  data: DistributionsResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onResetFilter: () => void;
}

const MAG_COLORS: Record<string, string> = Object.fromEntries(
  MAG_BAND_OPTIONS.map((o) => [o.value, o.color])
);

export const DistributionsPanel: React.FC<DistributionsPanelProps> = ({
  data,
  loading,
  error,
  onRetry,
  onResetFilter,
}) => {
  const [asTable, setAsTable] = useState(false);

  const total = data?.total_events ?? 0;
  const sharePct = (count: number) =>
    total > 0 ? Math.min(100, Math.max(0, (count * 100) / total)) : 0;

  return (
    <section className="panel data-panel" aria-label="Distribusi magnitudo dan kedalaman">
      <div className="panel-head">
        <div>
          <h2 className="panel-title">Distribusi Magnitudo &amp; Kedalaman</h2>
          <span className="panel-sub">Band deskriptif katalog (bukan kelas bahaya)</span>
        </div>
        <button
          type="button"
          className="btn btn-chip"
          aria-pressed={asTable}
          onClick={() => setAsTable((v) => !v)}
        >
          {asTable ? "Tampilan grafik" : "Tampilan tabel"}
        </button>
      </div>

      {error ? (
        <div className="state-box is-error" role="alert">
          <strong>Gagal memuat distribusi.</strong>
          <span>{error}</span>
          <button type="button" className="btn" onClick={onRetry}>
            Coba lagi
          </button>
        </div>
      ) : loading && !data ? (
        <div className="bar-list" aria-busy="true">
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="skeleton-block" style={{ height: 28 }} />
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
        <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          <div>
            <h3 style={{ fontSize: "1rem", marginBottom: 10 }}>Band Magnitudo</h3>
            {asTable ? (
              <div className="data-table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Band</th>
                      <th className="num">Jumlah</th>
                      <th className="num">%</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.magnitude_bands.map((row) => (
                      <tr key={row.band}>
                        <td>{magBandLabel(row.band)}</td>
                        <td className="num">{fmtInt(row.count)}</td>
                        <td className="num">{fmtPct(sharePct(row.count))}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="bar-list">
                {data.magnitude_bands.map((row) => {
                  const pct = sharePct(row.count);
                  return (
                    <div key={row.band} className="bar-row">
                      <div className="bar-row-head">
                        <span>{magBandLabel(row.band)}</span>
                        <span>
                          <strong>{fmtInt(row.count)}</strong> ({fmtPct(pct)})
                        </span>
                      </div>
                      <div className="bar-track" aria-hidden="true">
                        {row.count > 0 && (
                          <div
                            className="bar-fill"
                            style={{
                              width: `${pct}%`,
                              minWidth: "4px",
                              background: MAG_COLORS[row.band] || "#7A4B2A",
                            }}
                          />
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>

          <div>
            <h3 style={{ fontSize: "1rem", marginBottom: 10 }}>Band Kedalaman</h3>
            {asTable ? (
              <div className="data-table-wrap">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Band</th>
                      <th className="num">Jumlah</th>
                      <th className="num">%</th>
                      <th className="num">Ekstrem</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.depth_bands.map((row) => (
                      <tr key={row.band}>
                        <td>{depthBandLabel(row.band)}</td>
                        <td className="num">{fmtInt(row.count)}</td>
                        <td className="num">{fmtPct(sharePct(row.count))}</td>
                        <td className="num">{fmtInt(row.extreme_count)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="bar-list">
                {data.depth_bands.map((row) => {
                  const pct = sharePct(row.count);
                  return (
                    <div key={row.band} className="bar-row">
                      <div className="bar-row-head">
                        <span>{depthBandLabel(row.band)}</span>
                        <span>
                          <strong>{fmtInt(row.count)}</strong> ({fmtPct(pct)})
                        </span>
                      </div>
                      <div className="bar-track" aria-hidden="true">
                        {row.count > 0 && (
                          <div
                            className="bar-fill"
                            style={{
                              width: `${pct}%`,
                              minWidth: "4px",
                              background: "#7A4B2A",
                            }}
                          />
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      ) : null}
    </section>
  );
};
