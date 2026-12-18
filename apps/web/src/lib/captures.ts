import type { EventQuery } from "../api/client";
import type { EdgeDecision, EventView, HandoverReport, Verification } from "../api/types.gen";
import { oneOf } from "./urlState";

/** Under this many pixels across, plate letters are hard to read. */
export const MIN_PLATE_PX = 100;

export const VIEWS = ["needs-look", "all", "checked", "wrong", "audit"] as const;
export const DECISIONS = ["", "read", "held", "no_plate", "not_read"] as const;
export const BACKENDS = ["", "found", "not_found", "rejected", "error", "problem", "unasked", "skipped", "none"] as const;
export const SORTS = ["newest", "oldest", "least-sure", "random"] as const;
export const WINDOWS = [
  { hours: "6", label: "Last 6 hours" },
  { hours: "24", label: "Last 24 hours" },
  { hours: "72", label: "Last 3 days" },
  { hours: "168", label: "Last 7 days" },
  { hours: "720", label: "Last 30 days" },
] as const;
export const PAGE_SIZE = 25;

/** Every filter of the capture list, with its default. A value equal to its default stays out of the URL. */
export const CAPTURE_DEFAULTS = {
  view: "needs-look",
  gate: "",
  camera: "",
  decision: "",
  backend: "",
  q: "",
  hours: "168",
  from: "", // Oman dates, both included; they replace `hours`
  to: "",
  version: "", // a camera settings version, or "none" for captures from before versions
  release: "", // a model release, or "none"
  reason: "", // why a person should look: one of REASON_LABEL's keys
  exam: "", // "1": only captures that became exam images
  near: "", // "unanswered": checked fronts not yet judged close enough or too far
  sort: "newest",
  seed: "", // with the random order: the same seed gives the same order
  twins: "",
  page: "0",
  open: "", // the capture shown in the popup
};
export type CaptureQuery = typeof CAPTURE_DEFAULTS;

export const VIEW_LABEL: Record<(typeof VIEWS)[number], string> = {
  "needs-look": "Needs a look",
  all: "All",
  checked: "Checked",
  wrong: "Corrected",
  audit: "Audit",
};

export const DECISION_LABEL: Record<EdgeDecision | "not_read", string> = {
  read: "Read",
  held: "Unsure",
  no_plate: "No plate",
  not_read: "Seen, not read",
};

export const SORT_LABEL: Record<(typeof SORTS)[number], string> = {
  newest: "Newest first",
  oldest: "Oldest first",
  "least-sure": "Least sure first",
  random: "Random, repeatable",
};

export const BACKEND_LABEL: Record<string, string> = {
  found: "Vehicle found",
  not_found: "No vehicle found",
  rejected: "Request refused",
  error: "No answer",
  problem: "Refused or no answer",
  unasked: "Not asked or no result",
  skipped: "Not asked",
  none: "Not reported",
};

/** Why a capture needs a person, in words a colleague would use. */
export const REASON_LABEL: Record<string, string> = {
  held: "Unsure read",
  no_plate: "No plate found",
  backend_not_found: "Backend found no vehicle",
  backend_partial: "Backend matched only part",
  backend_failed: "Backend did not answer",
  small_vehicle: "Vehicle far away",
  frames_disagree: "Frames disagree",
  rare_plate: "Unusual plate colour",
};

export const REASONS = ["", ...Object.keys(REASON_LABEL)];

export const reasonText = (reason: string): string => REASON_LABEL[reason] ?? reason;

export const OUTCOME_LABEL: Record<string, string> = {
  right: "Read was right",
  corrected: "Corrected",
  not_front: "Not a front",
  unreadable: "Plate unreadable",
};

/** In the audit view an unchecked capture is typed blind: nothing the device or the backend said is shown. */
export const isBlind = (view: string, event: Pick<EventView, "review">): boolean => view === "audit" && event.review === null;

export function plateOf(event: Pick<EventView, "digits" | "letters">): string | null {
  return event.digits ? `${event.digits}${event.letters ?? ""}` : null;
}

export const percent = (value: number | null | undefined): string => (value == null ? "" : `${Math.round(value * 100)}%`);

/** One short phrase for the Backend column of a table. */
export function backendShort(verification: Verification | null): string {
  if (verification === null) return BACKEND_LABEL.none ?? "";
  switch (verification.status) {
    case "verified":
      return verification.match_type === "FULL_VEHICLE_NUMBER" || verification.match_type === null ? "Vehicle found" : `Found (${verification.match_type.replaceAll("_", " ").toLowerCase()})`;
    case "not_found":
      return BACKEND_LABEL.not_found ?? "";
    case "skipped":
      return BACKEND_LABEL.skipped ?? "";
    case "rejected":
      return BACKEND_LABEL.rejected ?? "";
    case "error":
      return BACKEND_LABEL.error ?? "";
  }
}

/** What the hardware controller did with a pass, in a few words. A dash while the answer is not in yet, or when the gate has no controller. */
export function handoverShort(report: HandoverReport | null): string {
  if (report === null) return "–";
  const why = report.note ? `: ${report.note}` : "";
  switch (report.outcome) {
    case "sent":
      return "Sent";
    case "refused":
      return `Refused${why}`;
    case "not_sent":
      return `Not sent${why}`;
  }
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;

/** The page's filters after the address has been checked: garbage in a pasted link becomes the default. */
export function parseCaptureQuery(raw: CaptureQuery) {
  const day = (value: string) => (DATE.test(value) ? value : "");
  const from = day(raw.from);
  return {
    ...raw,
    view: oneOf(raw.view, VIEWS, "needs-look"),
    decision: oneOf(raw.decision, DECISIONS, ""),
    backend: oneOf(raw.backend, BACKENDS, ""),
    reason: oneOf(raw.reason, REASONS, ""),
    near: oneOf(raw.near, ["", "unanswered"], ""),
    exam: oneOf(raw.exam, ["", "1"], ""),
    sort: oneOf(raw.sort, SORTS, "newest"),
    hours: oneOf(raw.hours, WINDOWS.map((w) => w.hours), "168"),
    from,
    to: from ? day(raw.to) : "", // a `to` without a `from` means nothing to the hub
    version: raw.version === "none" || /^\d+$/.test(raw.version) ? raw.version : "",
  };
}
export type ParsedCaptureQuery = ReturnType<typeof parseCaptureQuery>;

/** The filters that are set, as the request the hub understands (the page's `gate` is the hub's `device`). */
export function toEventQuery(values: ParsedCaptureQuery, fixedDevice?: string): EventQuery {
  const device = fixedDevice ?? values.gate;
  return {
    view: values.view,
    ...(device ? { device } : {}),
    ...(values.camera ? { camera: values.camera } : {}),
    ...(values.decision ? { decision: values.decision } : {}),
    ...(values.backend ? { backend: values.backend } : {}),
    ...(values.q.trim() ? { q: values.q.trim() } : {}),
    ...(values.from ? { from: values.from, ...(values.to ? { to: values.to } : {}) } : { hours: Number(values.hours) }),
    ...(values.version ? { version: values.version } : {}),
    ...(values.release ? { release: values.release } : {}),
    ...(values.reason ? { reason: values.reason } : {}),
    ...(values.near ? { near: "unanswered" as const } : {}),
    ...(values.exam ? { exam: "1" as const } : {}),
    sort: values.sort,
    ...(values.sort === "random" && values.seed ? { seed: values.seed } : {}),
    ...(values.twins === "hide" ? { dedupe: "1" as const } : {}),
  };
}
