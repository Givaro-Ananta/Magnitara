import React, { useCallback, useEffect, useRef, useState } from "react";
import { TrendGranularity, TrendsResponse } from "../types";
import { fmtInt, fmtPeriod, fmtUtc } from "../utils/format";

export interface TrendsPanelProps {
  data: TrendsResponse | null;
  granularity: TrendGranularity;
  onGranularityChange: (g: TrendGranularity) => void;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onResetFilter: () => void;
}

export const TrendsPanel: React.FC<TrendsPanelProps> = ({
  data,
  granularity,
  onGranularityChange,
  loading,
  error,
  onRetry,
  onResetFilter,
}) => {
  const [asTable, setAsTable] = useState(false);
  const [activeIdx, setActiveIdx] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const series = data?.series || [];
  const maxVal = Math.max(...series.map((s) => s.total), 1);
  const partialNotice = data?.partial_year_notice;
  const hasPartialPoint = series.some((s) => s.is_partial);

  useEffect(() => {
    setActiveIdx(null);
  }, [data, granularity]);

  const vbWidth = 460;
  const vbHeight = 232;
  const padTop = 30;
  const padBottom = 40;
  const padLeft = 50;
  const padRight = 24;
  const plotWidth = vbWidth - padLeft - padRight;
  const plotHeight = vbHeight - padTop - padBottom;

  const coords = series.map((s, idx) => {
    const x =
      series.length === 1
        ? padLeft + plotWidth / 2
        : padLeft + (idx / (series.length - 1)) * plotWidth;
    const y = padTop + plotHeight - (s.total / maxVal) * plotHeight;
    return { ...s, idx, x, y };
  });

  const fullPoints = coords.filter((pt) => !pt.is_partial);
  const fullPolyline = fullPoints.map((pt) => `${pt.x.toFixed(1)},${pt.y.toFixed(1)}`).join(" ");

  const partialSegments: Array<{ x1: number; y1: number; x2: number; y2: number; key: string }> = [];
  for (let i = 1; i < coords.length; i++) {
    if (coords[i].is_partial || coords[i - 1].is_partial) {
      partialSegments.push({
        x1: coords[i - 1].x,
        y1: coords[i - 1].y,
        x2: coords[i].x,
        y2: coords[i].y,
        key: `${coords[i - 1].period}-${coords[i].period}`,
      });
    }
  }

  const xLabelIndices = new Set<number>();
  if (coords.length > 0) {
    const lastIdx = coords.length - 1;
    const lastX = coords[lastIdx].x;
    const minGapPx = granularity === "month" ? 96 : 54;
    xLabelIndices.add(0);
    let prevX = coords[0].x;
    for (let i = 1; i < lastIdx; i++) {
      if (coords[i].x - prevX >= minGapPx && lastX - coords[i].x >= minGapPx) {
        xLabelIndices.add(i);
        prevX = coords[i].x;
      }
    }
    xLabelIndices.add(lastIdx);
  }

  const inspected = activeIdx !== null ? coords[activeIdx] : coords[coords.length - 1] || null;

  const selectNearestFromClientX = useCallback(
    (clientX: number) => {
      const svg = svgRef.current;
      if (!svg || coords.length === 0) return;
      const rect = svg.getBoundingClientRect();
      if (rect.width <= 0) return;
      const svgX = ((clientX - rect.left) / rect.width) * vbWidth;
      if (svgX < padLeft - 14 || svgX > padLeft + plotWidth + 14) return;
      if (coords.length === 1) {
        setActiveIdx(0);
        return;
      }
      const clamped = Math.max(padLeft, Math.min(padLeft + plotWidth, svgX));
      const ratio = (clamped - padLeft) / plotWidth;
      const nearest = Math.round(ratio * (coords.length - 1));
      setActiveIdx(Math.max(0, Math.min(coords.length - 1, nearest)));
    },
    [coords.length, padLeft, plotWidth, vbWidth]
  );

  return (
    <section id="distribusi-tren" className="panel data-panel" aria-label="Tren jumlah gempa">
      <div className="panel-head">
        <div>
          <h2 className="panel-title">
            Jumlah Gempa Tercatat per {granularity === "year" ? "Tahun" : "Bulan"} (UTC)
          </h2>
          <span className="panel-sub">
            Periode parsial ditandai garis putus-putus dan titik berbingkai, tidak dibandingkan langsung dengan tahun penuh.
          </span>
        </div>

        <div className="btn-group">
          <div className="mode-group" role="group" aria-label="Pilihan rentang tren">
            <button
              type="button"
              className={`mode-btn${granularity === "year" ? " is-active" : ""}`}
              aria-pressed={granularity === "year"}
              onClick={() => onGranularityChange("year")}
            >
              Tahunan
            </button>
            <button
              type="button"
              className={`mode-btn${granularity === "month" ? " is-active" : ""}`}
              aria-pressed={granularity === "month"}
              onClick={() => onGranularityChange("month")}
            >
              Bulanan
            </button>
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
      </div>

      {hasPartialPoint && partialNotice && (
        <div style={{ marginBottom: 10 }}>
          <span className="partial-notice">
            Tahun {partialNotice.year} parsial s.d. {fmtUtc(partialNotice.cutoff_utc)}
          </span>
        </div>
      )}

      {error ? (
        <div className="state-box is-error" role="alert">
          <strong>Gagal memuat tren waktu.</strong>
          <span>{error}</span>
          <button type="button" className="btn" onClick={onRetry}>
            Coba lagi
          </button>
        </div>
      ) : loading && series.length === 0 ? (
        <div className="skeleton-block" style={{ height: 216 }} aria-busy="true" />
      ) : series.length === 0 ? (
        <div className="state-box">
          <span>Tidak ada kejadian tercatat untuk filter ini.</span>
          <button type="button" className="btn" onClick={onResetFilter}>
            Reset filter
          </button>
        </div>
      ) : asTable ? (
        <div className="data-table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Periode (UTC)</th>
                <th className="num">Jumlah kejadian</th>
                <th>Status periode</th>
              </tr>
            </thead>
            <tbody>
              {series.map((s) => (
                <tr key={s.period}>
                  <td>{fmtPeriod(s.period)}</td>
                  <td className="num">{fmtInt(s.total)}</td>
                  <td>
                    {s.is_partial && s.cutoff_utc
                      ? `Parsial s.d. ${fmtUtc(s.cutoff_utc)}`
                      : "Penuh"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <>
          {inspected && (
            <div className="trend-readout" aria-live="polite">
              <span>
                <strong>
                  {inspected.is_partial ? `${fmtPeriod(inspected.period)}*` : fmtPeriod(inspected.period)}
                </strong>
                : <strong>{fmtInt(inspected.total)}</strong> kejadian
                {inspected.is_partial && inspected.cutoff_utc
                  ? ` (parsial s.d. ${fmtUtc(inspected.cutoff_utc)})`
                  : ""}
              </span>
              {hasPartialPoint && (
                <span className="trend-legend-inline">
                  <span className="trend-legend-item">
                    <span className="trend-swatch" aria-hidden="true" />
                    Saat ini
                  </span>
                </span>
              )}
            </div>
          )}

          <div className="trend-svg-wrap">
            <svg
              ref={svgRef}
              className="trend-svg"
              viewBox={`0 0 ${vbWidth} ${vbHeight}`}
              role="img"
              aria-label={`Grafik garis jumlah gempa per ${granularity === "year" ? "tahun" : "bulan"}`}
              onMouseMove={(e) => selectNearestFromClientX(e.clientX)}
              onClick={(e) => selectNearestFromClientX(e.clientX)}
              onTouchStart={(e) => {
                if (e.touches[0]) selectNearestFromClientX(e.touches[0].clientX);
              }}
              onTouchMove={(e) => {
                if (e.touches[0]) selectNearestFromClientX(e.touches[0].clientX);
              }}
              onMouseLeave={() => setActiveIdx(null)}
            >
              {[0, 0.5, 1].map((frac) => {
                const y = padTop + plotHeight * (1 - frac);
                const val = Math.round(maxVal * frac);
                return (
                  <g key={frac}>
                    <line
                      x1={padLeft}
                      y1={y}
                      x2={vbWidth - padRight}
                      y2={y}
                      stroke="#D5DEE0"
                      strokeWidth="1"
                      strokeDasharray={frac === 0 ? undefined : "3 3"}
                    />
                    <text
                      x={padLeft - 8}
                      y={y + 4}
                      textAnchor="end"
                      fontSize="12.5"
                      fill="#52646D"
                    >
                      {fmtInt(val)}
                    </text>
                  </g>
                );
              })}

              {coords
                .filter((pt) => pt.is_partial)
                .map((pt) => (
                  <rect
                    key={`band-${pt.period}`}
                    x={Math.max(padLeft, pt.x - 16)}
                    y={padTop}
                    width={Math.min(32, vbWidth - padRight - Math.max(padLeft, pt.x - 16) + 12)}
                    height={plotHeight}
                    fill="#FFF1CC"
                    opacity="0.6"
                  />
                ))}

              {fullPoints.length > 1 && (
                <polyline
                  fill="none"
                  stroke="#0F6670"
                  strokeWidth="2.4"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  points={fullPolyline}
                />
              )}

              {partialSegments.map((seg) => (
                <line
                  key={seg.key}
                  x1={seg.x1}
                  y1={seg.y1}
                  x2={seg.x2}
                  y2={seg.y2}
                  stroke="#6B4500"
                  strokeWidth="2.2"
                  strokeDasharray="5 4"
                  strokeLinecap="round"
                />
              ))}

              {coords.map((pt) => {
                const isSelected = activeIdx === pt.idx;
                const showXLabel = xLabelIndices.has(pt.idx);
                const showValLabel =
                  isSelected || (granularity === "year" && coords.length <= 12);
                const pointRadius =
                  granularity === "month" && coords.length > 24
                    ? isSelected
                      ? 4.5
                      : 2.2
                    : pt.is_partial
                      ? 5
                      : 4;

                return (
                  <g
                    key={pt.period}
                    className="trend-point-group"
                    onMouseEnter={() => setActiveIdx(pt.idx)}
                    onClick={() => setActiveIdx(pt.idx)}
                  >
                    <title>
                      {fmtPeriod(pt.period)}: {fmtInt(pt.total)} kejadian
                      {pt.is_partial && pt.cutoff_utc
                        ? ` (Parsial s.d. ${fmtUtc(pt.cutoff_utc)})`
                        : ""}
                    </title>

                    {isSelected && (
                      <>
                        <line
                          x1={pt.x}
                          y1={padTop}
                          x2={pt.x}
                          y2={padTop + plotHeight}
                          stroke="#6B7D86"
                          strokeWidth="1"
                          strokeDasharray="2 2"
                        />
                        <circle
                          cx={pt.x}
                          cy={pt.y}
                          r={pointRadius + 4.5}
                          fill={pt.is_partial ? "rgba(107, 69, 0, 0.18)" : "rgba(15, 102, 112, 0.18)"}
                        />
                      </>
                    )}

                    <circle
                      cx={pt.x}
                      cy={pt.y}
                      r={pointRadius}
                      fill={pt.is_partial ? "#FFF1CC" : "#0F6670"}
                      stroke={pt.is_partial ? "#6B4500" : "#FFFFFF"}
                      strokeWidth={pt.is_partial ? 2 : 1.5}
                    />

                    <circle className="trend-point-hit" cx={pt.x} cy={pt.y} r={14} fill="transparent" />

                    {showValLabel && (
                      <text
                        x={pt.x}
                        y={Math.max(14, pt.y - 10)}
                        textAnchor="middle"
                        fontSize="12"
                        fontWeight="600"
                        fill="#14222B"
                        stroke="#FFFFFF"
                        strokeWidth="3"
                        paintOrder="stroke"
                      >
                        {fmtInt(pt.total)}
                      </text>
                    )}

                    {showXLabel && (
                      <text
                        x={pt.x}
                        y={vbHeight - 12}
                        textAnchor={
                          pt.idx === 0
                            ? "start"
                            : pt.idx === coords.length - 1
                              ? "end"
                              : "middle"
                        }
                        fontSize="12.5"
                        fill={pt.is_partial ? "#6B4500" : "#52646D"}
                        fontWeight={pt.is_partial ? "700" : "400"}
                      >
                        {pt.is_partial ? `${fmtPeriod(pt.period, true)}*` : fmtPeriod(pt.period, true)}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
          </div>
        </>
      )}
    </section>
  );
};
