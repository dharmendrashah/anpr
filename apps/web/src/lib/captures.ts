import type { EdgeDecision, EventView, Verification } from "../api/types.gen";

/** Under this many pixels across, plate letters are hard to read. */
export const MIN_PLATE_PX = 100;

export const VIEWS = ["needs-look", "all", "checked", "wrong"] as const;
export const DECISIONS = ["", "read", "held", "no_plate"] as const;
export const BACKENDS = ["", "found", "not_found", "problem", "skipped", "none"] as const;
export const SORTS = ["newest", "oldest", "least-sure"] as const;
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
  sort: "newest",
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
};

export const DECISION_LABEL: Record<EdgeDecision, string> = {
  read: "Read",
  held: "Unsure",
  no_plate: "No plate",
};

export const SORT_LABEL: Record<(typeof SORTS)[number], string> = {
  newest: "Newest first",
  oldest: "Oldest first",
  "least-sure": "Least sure first",
};

export const BACKEND_LABEL: Record<string, string> = {
  found: "Vehicle found",
  not_found: "No vehicle found",
  problem: "No answer",
  skipped: "Not asked",
  none: "Not reported",
};

/** Why a capture needs a person, in words a colleague would use. */
export const REASON_LABEL: Record<string, string> = {
  held: "Unsure read",
  no_plate: "No plate found",
  backend_not_found: "Backend found no vehicle",
  small_vehicle: "Vehicle far away",
  frames_disagree: "Frames disagree",
};

export const reasonText = (reason: string): string => REASON_LABEL[reason] ?? reason;

export const OUTCOME_LABEL: Record<string, string> = {
  right: "Read was right",
  corrected: "Corrected",
  not_front: "Not a front",
  unreadable: "Plate unreadable",
};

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
    default:
      return BACKEND_LABEL.problem ?? "";
  }
}

/** The filters that are set, as the request the hub understands (the page's `gate` is the hub's `device`). */
export function toEventQuery(values: CaptureQuery, fixedDevice?: string) {
  const device = fixedDevice ?? values.gate;
  return {
    view: values.view,
    ...(device ? { device } : {}),
    ...(values.camera ? { camera: values.camera } : {}),
    ...(values.decision ? { decision: values.decision as EdgeDecision } : {}),
    ...(values.backend ? { backend: values.backend } : {}),
    ...(values.q.trim() ? { q: values.q.trim() } : {}),
    hours: Number(values.hours),
    sort: values.sort,
    ...(values.twins === "hide" ? { dedupe: "1" as const } : {}),
  };
}
