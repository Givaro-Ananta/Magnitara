import React, { useEffect, useRef, useState } from "react";
import {
  ALL_REGION_GROUPS,
  DEPTH_BAND_OPTIONS,
  FilterState,
  MAG_BAND_OPTIONS,
  PeriodPreset,
} from "../types";
import {
  dateInputToEndIso,
  dateInputToStartIso,
  fmtDateUtc,
  isoToDateInput,
  presetWindow,
} from "../utils/format";

export interface FilterBarProps {
  filters: FilterState;
  onChange: (next: FilterState) => void;
  onReset: () => void;
}

type OpenMenu = "region" | "mag" | "depth" | null;

function toggleInList(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

export const FilterBar: React.FC<FilterBarProps> = ({ filters, onChange, onReset }) => {
  const [openMenu, setOpenMenu] = useState<OpenMenu>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const mobileTriggerRef = useRef<HTMLButtonElement | null>(null);
  const sheetCloseBtnRef = useRef<HTMLButtonElement | null>(null);
  const regionBtnRef = useRef<HTMLButtonElement | null>(null);
  const magBtnRef = useRef<HTMLButtonElement | null>(null);
  const depthBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (sheetOpen) {
      sheetCloseBtnRef.current?.focus();
    }
  }, [sheetOpen]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        if (openMenu) {
          const trigger =
            openMenu === "region"
              ? regionBtnRef.current
              : openMenu === "mag"
                ? magBtnRef.current
                : depthBtnRef.current;
          setOpenMenu(null);
          trigger?.focus();
        }
        if (sheetOpen) {
          setSheetOpen(false);
          mobileTriggerRef.current?.focus();
        }
      }
    }
    function onDocClick(e: MouseEvent) {
      if (panelRef.current && !panelRef.current.contains(e.target as Node)) {
        setOpenMenu(null);
      }
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDocClick);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDocClick);
    };
  }, [sheetOpen, openMenu]);

  const applyPreset = (preset: PeriodPreset) => {
    const w = presetWindow(preset);
    onChange({ ...filters, preset, start: w.start, end: w.end, page: 1 });
  };

  const activeFilterSummary = [
    filters.preset === "30d"
      ? "30 hari"
      : filters.preset === "1y"
      ? "1 tahun"
      : filters.preset === "all"
      ? "2016 hingga 2026"
      : `${fmtDateUtc(filters.start)} s.d. ${fmtDateUtc(filters.end)}`,
    filters.regions.length > 0 ? `${filters.regions.length} wilayah` : "Semua wilayah",
    filters.magBands.length > 0 ? `${filters.magBands.length} band M` : null,
    filters.depthBands.length > 0 ? `${filters.depthBands.length} band kedalaman` : null,
  ]
    .filter(Boolean)
    .join(", ");

  const renderControls = (isMobileSheet: boolean) => (
    <div className="filter-panel">
      <div className="filter-row">
        <div className="filter-group">
          <span className="filter-label">Periode cepat (UTC)</span>
          <div className="btn-group" role="group" aria-label="Periode cepat">
            {(
              [
                { value: "30d", label: "30 hari" },
                { value: "1y", label: "1 tahun" },
                { value: "all", label: "2016-2026" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.value}
                type="button"
                className={`btn btn-chip${filters.preset === opt.value ? " is-selected" : ""}`}
                aria-pressed={filters.preset === opt.value}
                onClick={() => applyPreset(opt.value)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="filter-group">
          <label className="filter-label" htmlFor={isMobileSheet ? "m-start" : "d-start"}>
            Mulai (UTC)
          </label>
          <input
            id={isMobileSheet ? "m-start" : "d-start"}
            type="date"
            className="date-input"
            value={isoToDateInput(filters.start)}
            min="2016-01-01"
            max="2026-12-31"
            onChange={(e) =>
              onChange({
                ...filters,
                preset: "custom",
                start: dateInputToStartIso(e.target.value),
                page: 1,
              })
            }
          />
        </div>

        <div className="filter-group">
          <label className="filter-label" htmlFor={isMobileSheet ? "m-end" : "d-end"}>
            Sampai (UTC)
          </label>
          <input
            id={isMobileSheet ? "m-end" : "d-end"}
            type="date"
            className="date-input"
            value={isoToDateInput(filters.end)}
            min="2016-01-01"
            max="2026-12-31"
            onChange={(e) =>
              onChange({
                ...filters,
                preset: "custom",
                end: dateInputToEndIso(e.target.value),
                page: 1,
              })
            }
          />
        </div>

        {!isMobileSheet ? (
          <>
            <div className="filter-group filter-dropdown">
              <span className="filter-label">Wilayah</span>
              <button
                ref={regionBtnRef}
                type="button"
                className="btn"
                aria-expanded={openMenu === "region"}
                onClick={() => setOpenMenu(openMenu === "region" ? null : "region")}
              >
                {filters.regions.length > 0 ? `Wilayah (${filters.regions.length})` : "Semua wilayah"}
              </button>
              {openMenu === "region" && (
                <div className="filter-popover" role="group" aria-label="Pilih kategori wilayah">
                  {ALL_REGION_GROUPS.map((grp) => (
                    <label key={grp} className="checkbox-row">
                      <input
                        type="checkbox"
                        checked={filters.regions.includes(grp)}
                        onChange={() =>
                          onChange({
                            ...filters,
                            regions: toggleInList(filters.regions, grp),
                            page: 1,
                          })
                        }
                      />
                      <span>{grp}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>

            <div className="filter-group filter-dropdown">
              <span className="filter-label">Magnitudo</span>
              <button
                ref={magBtnRef}
                type="button"
                className="btn"
                aria-expanded={openMenu === "mag"}
                onClick={() => setOpenMenu(openMenu === "mag" ? null : "mag")}
              >
                {filters.magBands.length > 0 ? `Magnitudo (${filters.magBands.length})` : "Semua band"}
              </button>
              {openMenu === "mag" && (
                <div className="filter-popover" role="group" aria-label="Pilih band magnitudo">
                  {MAG_BAND_OPTIONS.map((opt) => (
                    <label key={opt.value} className="checkbox-row">
                      <input
                        type="checkbox"
                        checked={filters.magBands.includes(opt.value)}
                        onChange={() =>
                          onChange({
                            ...filters,
                            magBands: toggleInList(filters.magBands, opt.value),
                            page: 1,
                          })
                        }
                      />
                      <span
                        className="legend-dot"
                        style={{
                          width: `${Math.min(opt.diameter, 16)}px`,
                          height: `${Math.min(opt.diameter, 16)}px`,
                          background: opt.color,
                        }}
                        aria-hidden="true"
                      />
                      <span>{opt.label}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>

            <div className="filter-group filter-dropdown">
              <span className="filter-label">Kedalaman</span>
              <button
                ref={depthBtnRef}
                type="button"
                className="btn"
                aria-expanded={openMenu === "depth"}
                onClick={() => setOpenMenu(openMenu === "depth" ? null : "depth")}
              >
                {filters.depthBands.length > 0 ? `Kedalaman (${filters.depthBands.length})` : "Semua kedalaman"}
              </button>
              {openMenu === "depth" && (
                <div className="filter-popover" role="group" aria-label="Pilih band kedalaman">
                  {DEPTH_BAND_OPTIONS.map((opt) => (
                    <label key={opt.value} className="checkbox-row">
                      <input
                        type="checkbox"
                        checked={filters.depthBands.includes(opt.value)}
                        onChange={() =>
                          onChange({
                            ...filters,
                            depthBands: toggleInList(filters.depthBands, opt.value),
                            page: 1,
                          })
                        }
                      />
                      <span>{opt.label}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>
          </>
        ) : (
          <>
            <fieldset className="filter-group" style={{ border: 0, padding: 0, margin: 0, width: "100%" }}>
              <legend className="filter-label">Wilayah</legend>
              <div className="btn-group">
                {ALL_REGION_GROUPS.map((grp) => (
                  <button
                    key={grp}
                    type="button"
                    className={`btn btn-chip${filters.regions.includes(grp) ? " is-selected" : ""}`}
                    aria-pressed={filters.regions.includes(grp)}
                    onClick={() =>
                      onChange({
                        ...filters,
                        regions: toggleInList(filters.regions, grp),
                        page: 1,
                      })
                    }
                  >
                    {grp}
                  </button>
                ))}
              </div>
            </fieldset>

            <fieldset className="filter-group" style={{ border: 0, padding: 0, margin: 0, width: "100%" }}>
              <legend className="filter-label">Magnitudo</legend>
              <div className="btn-group">
                {MAG_BAND_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`btn btn-chip${filters.magBands.includes(opt.value) ? " is-selected" : ""}`}
                    aria-pressed={filters.magBands.includes(opt.value)}
                    onClick={() =>
                      onChange({
                        ...filters,
                        magBands: toggleInList(filters.magBands, opt.value),
                        page: 1,
                      })
                    }
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </fieldset>

            <fieldset className="filter-group" style={{ border: 0, padding: 0, margin: 0, width: "100%" }}>
              <legend className="filter-label">Kedalaman</legend>
              <div className="btn-group">
                {DEPTH_BAND_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`btn btn-chip${filters.depthBands.includes(opt.value) ? " is-selected" : ""}`}
                    aria-pressed={filters.depthBands.includes(opt.value)}
                    onClick={() =>
                      onChange({
                        ...filters,
                        depthBands: toggleInList(filters.depthBands, opt.value),
                        page: 1,
                      })
                    }
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </fieldset>
          </>
        )}

        <div className="filter-group">
          <button type="button" className="btn" onClick={onReset}>
            Reset filter
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <section className="panel" aria-label="Filter bersama" ref={panelRef}>
      <div className="desktop-filter-body">{renderControls(false)}</div>

      <div className="mobile-filter-bar">
        <div style={{ minWidth: 0 }}>
          <div className="filter-label">Filter aktif</div>
          <div style={{ fontSize: "0.8125rem", fontWeight: 500 }}>{activeFilterSummary}</div>
        </div>
        <button
          ref={mobileTriggerRef}
          type="button"
          className="btn btn-primary"
          aria-expanded={sheetOpen}
          onClick={() => setSheetOpen(true)}
        >
          Ubah filter
        </button>
      </div>

      {sheetOpen && (
        <div
          className="sheet-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label="Filter bersama"
          onClick={(e) => {
            if (e.target === e.currentTarget) {
              setSheetOpen(false);
              mobileTriggerRef.current?.focus();
            }
          }}
        >
          <div className="sheet-panel">
            <div className="panel-head" style={{ marginBottom: 4 }}>
              <h2 className="panel-title">Filter bersama</h2>
              <button
                ref={sheetCloseBtnRef}
                type="button"
                className="btn"
                onClick={() => {
                  setSheetOpen(false);
                  mobileTriggerRef.current?.focus();
                }}
              >
                Tutup
              </button>
            </div>
            {renderControls(true)}
          </div>
        </div>
      )}
    </section>
  );
};
