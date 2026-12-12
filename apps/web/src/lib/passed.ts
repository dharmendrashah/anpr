import type { CheckQuery, PassedQuery } from "../api/client";
import type { ModelRow, PassedSteps, StepTimes, Verification } from "../api/types.gen";
import { PAGE_SIZE, WINDOWS } from "./captures";
import { formatMs } from "./edge";
import { modelLabel, modelVersionName } from "./modelTypes";
import { wholeNumber } from "./urlState";

/** The filters of the Passed by backend page. The names match the capture list's, so a popup reads them the same way. */
export const PASSED_DEFAULTS = { gate: "", q: "", hours: "168", from: "", to: "", page: "0", open: "" };
export type PassedFilters = typeof PASSED_DEFAULTS;

const DATE = /^\d{4}-\d{2}-\d{2}$/;

function period(raw: PassedFilters): Pick<PassedQuery, "hours" | "from" | "to"> {
  if (DATE.test(raw.from)) return { from: raw.from, ...(DATE.test(raw.to) ? { to: raw.to } : {}) };
  const hours = wholeNumber(raw.hours, 168, 1);
  return { hours: WINDOWS.some((w) => w.hours === String(hours)) ? hours : 168 };
}

/** What the totals are counted over. The same filters go to the list, so the two cover the same captures. */
export function toPassedQuery(raw: PassedFilters): PassedQuery {
  return { ...(raw.gate ? { device: raw.gate } : {}), ...(raw.q.trim() ? { q: raw.q.trim() } : {}), ...period(raw) };
}

/** One page of the captures the backend found a vehicle for, newest first. */
export function toListQuery(raw: PassedFilters, page: number): CheckQuery {
  return {
    ...toPassedQuery(raw),
    source: "gate",
    view: "all",
    backend: "found",
    sort: "newest",
    limit: PAGE_SIZE,
    offset: page * PAGE_SIZE,
  };
}

/** "the last 7 days", or the dates asked for. */
export function periodText(raw: PassedFilters): string {
  if (DATE.test(raw.from)) return raw.to && raw.to !== raw.from ? `${raw.from} to ${raw.to}` : raw.from;
  const hours = String(period(raw).hours ?? 168);
  return (WINDOWS.find((w) => w.hours === hours)?.label ?? "Last 7 days").toLowerCase();
}

export type Versions = ReadonlyMap<string, number>;

/** "Plate finder v7". A model the hub no longer lists (a pinned file) is "Plate finder (older)", never its id. */
export function modelName(row: Pick<ModelRow, "task" | "model_id">, versions: Versions): string {
  const version = versions.get(row.model_id);
  return version === undefined ? `${modelLabel(row.task)} (older)` : modelVersionName(row.task, version);
}

/** "398 of 1,200 (33%)". Nothing when the backend answered for none. */
export function agreed(row: Pick<ModelRow, "answered" | "exact">): string {
  if (row.answered === 0) return "–";
  return `${row.exact} of ${row.answered} (${Math.round((100 * row.exact) / row.answered)}%)`;
}

/** The one sentence over the totals. */
export function headline(exact: number, partial: number, steps: PassedSteps, text: string): string {
  const matches = `${exact} exact and ${partial} partial matches in the ${text}.`;
  if (steps.whole.n === 0) return matches;
  return `${matches} Typical whole pass ${formatMs(steps.whole.median_ms)}, of which the backend check is ${formatMs(steps.backend.median_ms)}.`;
}

/** Slower than the slow case of its step: one of the slowest 1 in 20. Needs the totals; without them nothing is bold. */
export function isSlow(ms: number | null | undefined, step: StepTimes | undefined): boolean {
  return ms != null && step?.p95_ms != null && ms > step.p95_ms;
}

const MATCH_LABEL: Record<string, string> = {
  ALL_DIGITS: "All digits",
  FIRST_3_DIGITS: "First 3 digits",
  LAST_3_DIGITS: "Last 3 digits",
  FULL_VEHICLE_NUMBER: "Full vehicle number",
};

export function matchedOn(verification: Verification | null): string {
  const kind = verification?.match_type;
  if (!kind) return "–";
  const known = MATCH_LABEL[kind];
  if (known) return known;
  const words = kind.replaceAll("_", " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
