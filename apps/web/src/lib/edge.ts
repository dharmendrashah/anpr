import { HUB_CLASSES } from "../api/classes.gen";
import type { EventView, Verification } from "../api/types.gen";

export type Tone = "good" | "warn" | "bad" | "none";

export interface Step {
  key: "vehicle" | "plate" | "ocr" | "backend";
  label: string;
  ms: number | null;
  tone: Tone;
  result: string;
}

const percent = (value: number | null | undefined): string => (value == null ? "" : `${Math.round(value * 100)}%`);

function detection(event: EventView, name: (typeof HUB_CLASSES)[number]) {
  const id = HUB_CLASSES.indexOf(name);
  return event.detections.find((d) => d.class_id === id);
}

export function backendResult(verification: Verification | null): { tone: Tone; result: string } {
  if (verification === null) return { tone: "none", result: "Not reported by this device" };
  switch (verification.status) {
    case "verified": {
      const parts = [verification.match_type, verification.matched_value, verification.next_action && `next: ${verification.next_action}`];
      return { tone: verification.match_type === "FULL_VEHICLE_NUMBER" ? "good" : "warn", result: `Vehicle found · ${parts.filter(Boolean).join(" · ")}` };
    }
    case "not_found":
      return { tone: "bad", result: `No vehicle found for ${verification.queried ?? "this plate"}` };
    case "rejected":
      return { tone: "bad", result: `Backend refused the request${verification.message ? `: ${verification.message}` : ""}` };
    case "error":
      return { tone: "bad", result: `No answer${verification.message ? `: ${verification.message}` : ""}` };
    case "skipped":
      return { tone: "none", result: verification.message ?? "Not asked" };
  }
}

/** The four steps a vehicle goes through, each with what it took and what it found. */
export function vehicleSteps(event: EventView): Step[] {
  const timings = event.timings;
  const truck = detection(event, "truck_front");
  const plate = detection(event, "plate");
  const ignored = event.other_vehicles > 0 ? ` · ${event.other_vehicles} other vehicle${event.other_vehicles === 1 ? "" : "s"} ignored` : "";

  const vehicle: Step = {
    key: "vehicle",
    label: "Vehicle front",
    ms: timings?.vehicle_ms ?? null,
    tone: truck ? "good" : "bad",
    result: truck ? `Found${truck.confidence != null ? ` · ${percent(truck.confidence)} sure` : ""}${event.vehicle_area != null ? ` · ${percent(event.vehicle_area)} of the frame` : ""}${ignored}` : "Not found",
  };
  const plateStep: Step = {
    key: "plate",
    label: "Number plate",
    ms: timings?.plate_ms ?? null,
    tone: plate ? "good" : "bad",
    result: plate ? `Found${plate.confidence != null ? ` · ${percent(plate.confidence)} sure` : ""}` : "No plate on the vehicle",
  };
  const read = event.digits ? `${event.digits}${event.letters ?? ""}` : null;
  const ocr: Step = {
    key: "ocr",
    label: "Plate reading",
    ms: timings?.ocr_ms ?? null,
    tone: read ? (event.decision === "read" ? "good" : "warn") : timings?.ocr_ms == null ? "none" : "bad",
    result: read
      ? `${read} · ${percent(event.ocr_confidence)} sure${event.frames_seen > 1 ? ` · ${event.agreeing_frames} of ${event.frames_seen} frames agree` : ""}${event.decision === "held" ? " · held for review" : ""}`
      : timings?.ocr_ms == null
        ? "Not run"
        : "Nothing could be read",
  };
  const backend: Step = { key: "backend", label: "Backend check", ms: timings?.backend_ms ?? null, ...backendResult(event.verification) };
  return [vehicle, plateStep, ocr, backend];
}

/** Each step's share of the longest step, for drawing bars. Steps that did not run have none. */
export function barShares(steps: Step[]): (number | null)[] {
  const longest = Math.max(0, ...steps.map((s) => s.ms ?? 0));
  return steps.map((s) => (s.ms === null ? null : longest === 0 ? 0 : s.ms / longest));
}

export function formatMs(ms: number | null | undefined): string {
  if (ms == null) return "–";
  return ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${ms} ms`;
}
