import type { AnalyticsQuery } from "../api/client";
import type { VehicleCounts } from "../api/types.gen";
import { toQueryString } from "./urlState";

export const RANGES = ["7d", "30d", "90d"] as const;
/** The most days the page can chart for now: this many complete days plus today. */
export const MAX_SPAN_DAYS = 90;
export const MIN_READS_FOR_RATE = 20;
export const OMAN_HOURS = 4;

/** Every filter of the analytics page, with its default. A value equal to its default stays out of the URL. */
export const ANALYTICS_DEFAULTS = {
  range: "7d",
  from: "", // Oman dates, both included; they replace `range`
  to: "",
  gate: "",
  camera: "",
  backend: "",
  version: "", // a camera settings version, or "none" for captures from before versions
  release: "", // a model release, or "none"
  twins: "", // "show" counts the second camera's copy of the same truck too
  sort: "day",
};
export type AnalyticsValues = typeof ANALYTICS_DEFAULTS;

export const SORT_KEYS = ["day", "seen", "read", "confirmed", "rate", "not_found", "rejected", "error", "unasked"] as const;
export type SortKey = (typeof SORT_KEYS)[number];

const DATE = /^\d{4}-\d{2}-\d{2}$/;
const BACKENDS = ["found", "not_found", "rejected", "error", "unasked"] as const;

export function parseSort(raw: string): { key: SortKey; ascending: boolean } {
  const ascending = raw.endsWith("-asc");
  const key = (SORT_KEYS as readonly string[]).find((k) => k === raw.replace(/-asc$/, ""));
  return { key: (key as SortKey | undefined) ?? "day", ascending };
}

/** The page's filters after the address has been checked: garbage in a pasted link becomes the default. */
export function parseAnalytics(raw: AnalyticsValues): AnalyticsValues {
  const day = (value: string) => (DATE.test(value) ? value : "");
  const from = day(raw.from);
  return {
    ...raw,
    range: (RANGES as readonly string[]).includes(raw.range) ? raw.range : "7d",
    from,
    to: from ? day(raw.to) : "", // a `to` without a `from` means nothing to the hub
    backend: (BACKENDS as readonly string[]).includes(raw.backend) ? raw.backend : "",
    version: raw.version === "none" || /^\d+$/.test(raw.version) ? raw.version : "",
    twins: raw.twins === "show" ? "show" : "",
  };
}

export function toAnalyticsQuery(values: AnalyticsValues): AnalyticsQuery {
  return {
    ...(values.from ? { from: values.from, ...(values.to ? { to: values.to } : {}) } : { range: values.range }),
    ...(values.gate ? { gate: values.gate } : {}),
    ...(values.camera ? { camera: values.camera } : {}),
    ...(values.backend ? { backend: values.backend } : {}),
    ...(values.version ? { version: values.version } : {}),
    ...(values.release ? { release: values.release } : {}),
    ...(values.twins === "show" ? { twins: "show" as const } : {}),
  };
}

/** How many of the filters other than the dates are set, for the "Filters (n)" button. */
export function filterCount(values: AnalyticsValues): number {
  return [values.gate, values.camera, values.backend, values.version, values.release, values.twins].filter(Boolean).length;
}

/** The Oman calendar day of an instant, as YYYY-MM-DD. Oman is UTC+4 all year. */
export function omanDay(iso: string): string {
  return new Date(new Date(iso).getTime() + OMAN_HOURS * 3_600_000).toISOString().slice(0, 10);
}

export function addDays(day: string, days: number): string {
  const moved = new Date(`${day}T00:00:00Z`);
  moved.setUTCDate(moved.getUTCDate() + days);
  return moved.toISOString().slice(0, 10);
}

export function daysBetween(first: string, last: string): number {
  return Math.round((Date.parse(`${last}T00:00:00Z`) - Date.parse(`${first}T00:00:00Z`)) / 86_400_000);
}

/** "5 Dec" for a day in the chart's axis. */
export function shortDay(day: string): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

export function longDay(day: string): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

/** The parts of a stacked bar, from the bottom up. `backend` is what the capture list filters on to show them. */
export const SEGMENTS = [
  { key: "confirmed", label: "Confirmed by backend", token: "--cap-confirmed", pattern: "solid", backend: "found" },
  { key: "not_found", label: "Backend does not know it", token: "--cap-unknown", pattern: "lines", backend: "not_found" },
  { key: "rejected", label: "Backend refused it", token: "--cap-refused", pattern: "dots", backend: "rejected" },
  { key: "error", label: "Backend error or no answer", token: "--cap-error", pattern: "cross", backend: "error" },
  { key: "unasked", label: "Not asked, no result", token: "--cap-unasked", pattern: "light", backend: "unasked" },
] as const;
export type SegmentKey = (typeof SEGMENTS)[number]["key"];

export const UNREAD = { key: "unread", label: "Seen, not read", token: "--cap-unread", pattern: "outline" } as const;

export const notRead = (counts: VehicleCounts) => counts.held + counts.no_plate;

/** "412 of 530 read were confirmed", for a count of reads that may be zero. */
export function confirmedLine(counts: VehicleCounts): string {
  if (counts.read === 0) return "No plates read";
  return `${counts.confirmed} of ${counts.read} read ${counts.read === 1 ? "was" : "were"} confirmed`;
}

/** A percentage only when there are enough reads for it to mean something. */
export function rateOf(counts: VehicleCounts): number | null {
  return counts.read >= MIN_READS_FOR_RATE ? Math.round((counts.confirmed / counts.read) * 100) : null;
}

export const rateText = (counts: VehicleCounts): string => {
  const rate = rateOf(counts);
  return rate === null ? "too few reads" : `${rate}%`;
};

/** What the capture list is asked to show for a bar, a number or a table cell. */
export interface Slice {
  from: string;
  to: string;
  backend?: string; // one backend answer; implies that the plate was read
  decision?: "read" | "not_read";
  gate?: string;
  camera?: string;
}

/** A link to the capture list showing exactly the captures behind a count. */
export function captureLink(values: AnalyticsValues, slice: Slice): string {
  const backend = slice.backend ?? values.backend;
  const decision = slice.decision ?? (backend ? "read" : "");
  return `/captures${toQueryString({
    view: "all",
    from: slice.from,
    to: slice.to,
    gate: slice.gate ?? values.gate,
    camera: slice.camera ?? values.camera,
    backend,
    decision,
    version: values.version,
    release: values.release,
    twins: values.twins === "show" ? "" : "hide",
  })}`;
}

/** The link from the capture list to the analytics page, keeping the filters the two share. */
export function analyticsLink(shared: { gate: string; camera: string; version: string; release: string; from: string; to: string }): string {
  return `/captures/analytics${toQueryString(shared)}`;
}
