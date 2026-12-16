import React from "react";
import { NON_LAND_REGION_GROUPS, RegionsResponse, TrendsResponse } from "../types";
import { fmtInt, fmtPct } from "../utils/format";

export interface RegionRankingProps {
  data: RegionsResponse | null;
  yearlyTrends: TrendsResponse | null;
  activeRegions: string[];
  loading: boolean;
  error: string | null;
  onToggleRegion: (regionGroup: string) => void;
  onRetry: () => void;
  onResetFilter: () => void;
}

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
        stroke="#0F6670"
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
  yearlyTrends,
  activeRegions,
  loading,
  error,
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
          <h2 className="panel-title">Klasifikasi &amp; Peringkat Wilayah</h2>
          <span className="panel-sub">
            {activeRegions.length > 0
              ? `Total dan persentase hanya mencakup ${activeRegions.length} kategori terpilih.`
              : "Klik baris untuk menyaring wilayah. 10 kategori direkonsiliasi ke total kejadian unik."}
          </span>
        </div>
        {data && (
          <span className="panel-sub">
            Rekonsiliasi: {data.reconciled ? "Cocok" : "Perlu cek"} ({fmtInt(total)})
          </span>
        )}
      </div>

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
    </section>
  );
};
