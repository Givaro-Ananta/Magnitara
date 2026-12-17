import { FeedMode, FilterState, PeriodPreset } from "../types";

const intFmt = new Intl.NumberFormat("id-ID", { maximumFractionDigits: 0 });
const dec1Fmt = new Intl.NumberFormat("id-ID", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const dec2Fmt = new Intl.NumberFormat("id-ID", { minimumFractionDigits: 1, maximumFractionDigits: 2 });
const coord2Fmt = new Intl.NumberFormat("id-ID", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const coord4Fmt = new Intl.NumberFormat("id-ID", { minimumFractionDigits: 4, maximumFractionDigits: 4 });

export function fmtCoords(lat: number, lon: number, decimals: 2 | 4 = 2): string {
  const f = decimals === 4 ? coord4Fmt : coord2Fmt;
  const latDir = lat >= 0 ? "LU" : "LS";
  const lonDir = lon >= 0 ? "BT" : "BB";
  return `${f.format(Math.abs(lat))}° ${latDir}, ${f.format(Math.abs(lon))}° ${lonDir}`;
}

export const SNAPSHOT_CUTOFF_ISO = "2026-12-15T16:17:11.230Z";
export const ARCHIVE_START_ISO = "2006-01-01T00:00:00.000Z";

export function fmtInt(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "Tidak tersedia";
  return intFmt.format(Math.round(n));
}

export function fmtMag(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "Tidak tersedia";
  return dec1Fmt.format(n);
}

export function fmtDepth(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "Tidak tersedia";
  return `${dec1Fmt.format(n)} km`;
}

export function fmtDistanceKm(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "Tidak tersedia";
  if (n > 0 && n < 0.1) return "< 0,1 km";
  return `${dec1Fmt.format(n)} km`;
}

export function fmtPct(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "Tidak tersedia";
  return `${dec2Fmt.format(n)}%`;
}

const MONTHS_ID = [
  "Januari",
  "Februari",
  "Maret",
  "April",
  "Mei",
  "Juni",
  "Juli",
  "Agustus",
  "September",
  "Oktober",
  "November",
  "Desember",
] as const;

const MONTHS_SHORT_ID = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "Mei",
  "Jun",
  "Jul",
  "Agu",
  "Sep",
  "Okt",
  "Nov",
  "Des",
] as const;

export function fmtDateUtc(iso: string | null | undefined): string {
  if (!iso) return "Tidak tersedia";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `${d.getUTCDate()} ${MONTHS_ID[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

export function fmtUtc(iso: string | null | undefined): string {
  if (!iso) return "Tidak tersedia";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (v: number) => String(v).padStart(2, "0");
  return `${d.getUTCDate()} ${MONTHS_ID[d.getUTCMonth()]} ${d.getUTCFullYear()}, ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())} UTC`;
}

export function fmtPeriod(period: string, short = false): string {
  const m = /^(\d{4})-(\d{2})$/.exec(period);
  if (!m) return period;
  const monthIdx = Number(m[2]) - 1;
  if (monthIdx < 0 || monthIdx > 11) return period;
  const monthName = short ? MONTHS_SHORT_ID[monthIdx] : MONTHS_ID[monthIdx];
  return `${monthName} ${m[1]}`;
}

const COMPASS_ID: Record<string, string> = {
  N: "utara",
  NNE: "utara-timur laut",
  NE: "timur laut",
  ENE: "timur-timur laut",
  E: "timur",
  ESE: "timur-tenggara",
  SE: "tenggara",
  SSE: "selatan-tenggara",
  S: "selatan",
  SSW: "selatan-barat daya",
  SW: "barat daya",
  WSW: "barat-barat daya",
  W: "barat",
  WNW: "barat-barat laut",
  NW: "barat laut",
  NNW: "utara-barat laut",
};

const WORD_DIR_ID: Record<string, string> = {
  north: "utara",
  south: "selatan",
  east: "timur",
  west: "barat",
  northeast: "timur laut",
  northwest: "barat laut",
  southeast: "tenggara",
  southwest: "barat daya",
  northern: "utara",
  southern: "selatan",
  eastern: "timur",
  western: "barat",
};

const GEO_NAME_REPLACEMENTS: Array<[RegExp, string]> = [
  [/\bState of Yap,\s*Federated States of Micronesia\b/gi, "Negara Bagian Yap, Federasi Mikronesia"],
  [/\bFederated States of Micronesia\b/gi, "Federasi Mikronesia"],
  [/\bPapua New Guinea\b/gi, "Papua Nugini"],
  [/\bEast Timor\b/gi, "Timor Leste"],
  [/\bPhilippines\b/gi, "Filipina"],
  [/\bPhilippine Islands\b/gi, "Kepulauan Filipina"],
  [/\bMicronesia\b/gi, "Mikronesia"],
  [/\bNicobar Islands\b/gi, "Kepulauan Nikobar"],
  [/\bSouth Indian Ocean\b/gi, "Samudra Hindia bagian selatan"],
  [/\bBanda Sea\b/gi, "Laut Banda"],
  [/\bMolucca Sea\b/gi, "Laut Maluku"],
  [/\bFlores Sea\b/gi, "Laut Flores"],
  [/\bCeram Sea\b/gi, "Laut Seram"],
  [/\bArafura Sea\b/gi, "Laut Arafura"],
  [/\bJava Sea\b/gi, "Laut Jawa"],
  [/\bSavu Sea\b/gi, "Laut Sawu"],
  [/\bCelebes Sea\b/gi, "Laut Sulawesi"],
  [/\bSunda Strait\b/gi, "Selat Sunda"],
  [/\bMakassar Strait\b/gi, "Selat Makassar"],
  [/\bMoro Gulf\b/gi, "Teluk Moro"],
  [/\bPulau Pulau Tanimbar\b/gi, "Pulau-Pulau Tanimbar"],
  [/\bNew Guinea\b/gi, "Nugini"],
  [/\bJava\b/g, "Jawa"],
];

export function fmtRegionNameId(name: string | null | undefined): string {
  if (!name) return "";
  let out = name.trim();
  for (const [pat, rep] of GEO_NAME_REPLACEMENTS) {
    out = out.replace(pat, rep);
  }
  return out;
}

export function fmtPlaceId(place: string | null | undefined): string {
  if (!place || !place.trim()) return "Tidak tersedia";
  const raw = place.trim();

  const distMatch = /^(\d+(?:\.\d+)?)\s*km\s+([NSEW]{1,3})\s+of\s+(.+)$/i.exec(raw);
  if (distMatch) {
    const distNum = Number(distMatch[1]);
    const distStr = Number.isInteger(distNum) ? intFmt.format(distNum) : dec1Fmt.format(distNum);
    const dir = COMPASS_ID[distMatch[2].toUpperCase()] || distMatch[2];
    const target = fmtRegionNameId(distMatch[3]);
    return `${distStr} km di ${dir} ${target}`;
  }

  const coastMatch = /^near\s+the\s+(north|south|east|west)\s+coast\s+of\s+(.+)$/i.exec(raw);
  if (coastMatch) {
    const dir = WORD_DIR_ID[coastMatch[1].toLowerCase()] || coastMatch[1].toLowerCase();
    return `Dekat pesisir ${dir} ${fmtRegionNameId(coastMatch[2])}`;
  }

  const relDirMatch =
    /^(northeast|northwest|southeast|southwest|north|south|east|west)\s+of\s+(?:the\s+)?(.+)$/i.exec(
      raw
    );
  if (relDirMatch) {
    const dir = WORD_DIR_ID[relDirMatch[1].toLowerCase()] || relDirMatch[1].toLowerCase();
    return `Di ${dir} ${fmtRegionNameId(relDirMatch[2])}`;
  }

  const adjDirMatch = /^(northern|southern|eastern|western)\s+([^,]+)(,\s*.+)?$/i.exec(raw);
  if (adjDirMatch) {
    const dir = WORD_DIR_ID[adjDirMatch[1].toLowerCase()] || adjDirMatch[1].toLowerCase();
    const core = fmtRegionNameId(adjDirMatch[2]);
    const tail = adjDirMatch[3] ? fmtRegionNameId(adjDirMatch[3]) : "";
    return `${core} bagian ${dir}${tail}`;
  }

  const regionMatch = /^(.+?)\s+region(,\s*.+)?$/i.exec(raw);
  if (regionMatch) {
    const core = fmtRegionNameId(regionMatch[1]);
    const tail = regionMatch[2] ? fmtRegionNameId(regionMatch[2]) : "";
    return `Wilayah ${core}${tail}`;
  }

  return fmtRegionNameId(raw);
}

export function fmtAgeSeconds(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return "Tidak diketahui";
  }
  if (seconds < 60) return `${Math.round(seconds)} detik`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} menit ${Math.round(seconds % 60)} detik`;
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  return `${hrs} jam ${mins} menit`;
}

export function presetWindow(preset: PeriodPreset, anchorIso = SNAPSHOT_CUTOFF_ISO): { start: string; end: string } {
  const anchor = new Date(anchorIso);
  const end = anchor.toISOString();
  if (preset === "30d") {
    const start = new Date(anchor.getTime() - 30 * 24 * 3600 * 1000).toISOString();
    return { start, end };
  }
  if (preset === "1y") {
    const start = new Date(anchor.getTime() - 365 * 24 * 3600 * 1000).toISOString();
    return { start, end };
  }
  return { start: ARCHIVE_START_ISO, end };
}

export function defaultFiltersForMode(mode: FeedMode): FilterState {
  const preset: PeriodPreset = mode === "live" ? "30d" : "1y";
  const win = presetWindow(preset);
  return {
    mode,
    preset,
    start: win.start,
    end: win.end,
    regions: [],
    magBands: [],
    depthBands: [],
    page: 1,
  };
}

export function parseFiltersFromUrl(search: string): FilterState {
  const params = new URLSearchParams(search);
  const rawMode = params.get("mode");
  const mode: FeedMode = rawMode === "live" || rawMode === "replay" ? rawMode : "historis";
  const base = defaultFiltersForMode(mode);

  const rawPreset = params.get("preset");
  if (rawPreset === "30d" || rawPreset === "1y" || rawPreset === "all" || rawPreset === "custom") {
    base.preset = rawPreset;
    if (rawPreset !== "custom") {
      const w = presetWindow(rawPreset);
      base.start = w.start;
      base.end = w.end;
    }
  }
  const start = params.get("start");
  const end = params.get("end");
  if (start) base.start = start;
  if (end) base.end = end;

  const regions = params.get("region");
  if (regions) base.regions = regions.split(",").map((s) => s.trim()).filter(Boolean);

  const magBands = params.get("mag_band");
  if (magBands) base.magBands = magBands.split(",").map((s) => s.trim()).filter(Boolean);

  const depthBands = params.get("depth_band");
  if (depthBands) base.depthBands = depthBands.split(",").map((s) => s.trim()).filter(Boolean);

  const page = Number(params.get("page") || "1");
  if (Number.isInteger(page) && page >= 1) base.page = page;

  return base;
}

export function writeFiltersToUrl(filters: FilterState): string {
  const params = new URLSearchParams();
  params.set("mode", filters.mode);
  params.set("preset", filters.preset);
  if (filters.start) params.set("start", filters.start);
  if (filters.end) params.set("end", filters.end);
  if (filters.regions.length > 0) params.set("region", filters.regions.join(","));
  if (filters.magBands.length > 0) params.set("mag_band", filters.magBands.join(","));
  if (filters.depthBands.length > 0) params.set("depth_band", filters.depthBands.join(","));
  if (filters.page > 1) params.set("page", String(filters.page));
  return `?${params.toString()}`;
}

export function isoToDateInput(iso: string): string {
  if (!iso) return "";
  return iso.slice(0, 10);
}

export function dateInputToStartIso(dateStr: string): string {
  return dateStr ? `${dateStr}T00:00:00.000Z` : "";
}

export function dateInputToEndIso(dateStr: string): string {
  return dateStr ? `${dateStr}T23:59:59.999Z` : "";
}

export function depthBandLabel(band: string): string {
  switch (band) {
    case "dangkal":
      return "Dangkal (<70 km)";
    case "menengah":
      return "Menengah (70 hingga <300 km)";
    case "dalam":
      return "Dalam (>=300 km)";
    default:
      return "Tidak diketahui";
  }
}

export function magBandLabel(band: string): string {
  switch (band) {
    case "4.5-<5.0":
      return "4,5 hingga <5,0";
    case "5.0-<6.0":
      return "5,0 hingga <6,0";
    case "6.0-<7.0":
      return "6,0 hingga <7,0";
    case ">=7.0":
      return ">=7,0";
    default:
      return band;
  }
}
