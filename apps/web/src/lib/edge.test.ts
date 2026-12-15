import { describe, expect, it } from "vitest";
import type { EventView } from "../api/types.gen";
import { backendResult, barShares, formatMs, vehicleSteps } from "./edge";

const event = (over: Partial<EventView> = {}): EventView => ({
  id: "e1", device_id: "g", gate: "WB01 in", camera_id: "c", captured_at: "2026-12-09T10:00:00Z", received_at: null,
  decision: "read", digits: "1871", letters: null, ocr_confidence: 0.93, vehicle_area: 0.16, plate_sharpness: 1.8, plate_width_px: null, settings_version: null,
  frames_seen: 6, agreeing_frames: 5, other_vehicles: 0, latency_ms: 300, handover: null, models: {}, software_version: "0.1.0", release_version: "1.0.0",
  detections: [
    { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.4, h: 0.4 }, confidence: 0.96, origin: "ai" },
    { class_id: 0, box: { cx: 0.5, cy: 0.55, w: 0.1, h: 0.04 }, confidence: 0.9, origin: "ai" },
  ],
  timings: { vehicle_ms: 120, plate_ms: 100, ocr_ms: 80, backend_ms: 130, total_ms: 430 },
  verification: { status: "verified", queried: "1871", match_type: "ALL_DIGITS", matched_value: "1871", next_action: "TARE_WEIGHT", http_status: 200, message: null },
  image_uri: null, image_uploaded: true, plate_kind: null, image_url: null, reasons: [], review: null, proposal: null, twin_of: null, image_id: null, exam: false, golden: false, frames: [],
  ...over,
});

describe("vehicle steps", () => {
  it("gives each step its time and what it found", () => {
    const [vehicle, plate, ocr, backend] = vehicleSteps(event());
    expect([vehicle?.ms, plate?.ms, ocr?.ms, backend?.ms]).toEqual([120, 100, 80, 130]);
    expect(vehicle?.result).toBe("Found · 96% sure · 16% of the frame");
    expect(plate?.result).toBe("Found · 90% sure");
    expect(ocr?.result).toBe("1871 · 93% sure · 5 of 6 frames agree");
    expect(backend?.result).toBe("Vehicle found · ALL_DIGITS · 1871 · next: TARE_WEIGHT");
  });

  it("says how many other vehicles were ignored", () => {
    expect(vehicleSteps(event({ other_vehicles: 1 }))[0]?.result).toContain("1 other vehicle ignored");
    expect(vehicleSteps(event({ other_vehicles: 3 }))[0]?.result).toContain("3 other vehicles ignored");
  });

  it("marks a held read as a warning and says it needs a person", () => {
    const ocr = vehicleSteps(event({ decision: "held", ocr_confidence: 0.5 }))[2];
    expect(ocr?.tone).toBe("warn");
    expect(ocr?.result).toContain("held for review");
  });

  it("handles a vehicle with no plate: nothing was read and the reading step did not run", () => {
    const steps = vehicleSteps(event({
      decision: "no_plate", digits: null, ocr_confidence: null, frames_seen: 1,
      detections: [{ class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.4, h: 0.4 }, confidence: 0.9, origin: "ai" }],
      timings: { vehicle_ms: 50, plate_ms: 30, ocr_ms: null, backend_ms: null, total_ms: 80 },
    }));
    expect(steps[1]).toMatchObject({ tone: "bad", result: "No plate on the vehicle" });
    expect(steps[2]).toMatchObject({ tone: "none", result: "Not run", ms: null });
  });

  it("says nothing could be read when the reader ran and found nothing", () => {
    const ocr = vehicleSteps(event({ digits: null, ocr_confidence: null, decision: "held" }))[2];
    expect(ocr).toMatchObject({ tone: "bad", result: "Nothing could be read" });
  });

  it("copes with an older device that sent no timings or verdict", () => {
    const steps = vehicleSteps(event({ timings: null, verification: null }));
    expect(steps.map((s) => s.ms)).toEqual([null, null, null, null]);
    expect(steps[3]).toMatchObject({ tone: "none", result: "Not reported by this device" });
  });
});

describe("backend result", () => {
  const base = { queried: "1871", match_type: null, matched_value: null, next_action: null, http_status: null, message: null };
  it("calls only a full-number match good: partial matches are a warning", () => {
    expect(backendResult({ ...base, status: "verified", match_type: "FULL_VEHICLE_NUMBER" }).tone).toBe("good");
    expect(backendResult({ ...base, status: "verified", match_type: "FIRST_3_DIGITS" }).tone).toBe("warn");
  });
  it("explains each way the backend can fail", () => {
    expect(backendResult({ ...base, status: "not_found" })).toEqual({ tone: "bad", result: "No vehicle found for 1871" });
    expect(backendResult({ ...base, status: "rejected", message: "no digits" }).result).toBe("Backend refused the request: no digits");
    expect(backendResult({ ...base, status: "error", message: "TimeoutError: slow" }).result).toBe("No answer: TimeoutError: slow");
    expect(backendResult({ ...base, status: "error" }).result).toBe("No answer");
    expect(backendResult({ ...base, status: "skipped", message: "not asked: the read was held" })).toEqual({ tone: "none", result: "not asked: the read was held" });
    expect(backendResult({ ...base, status: "skipped" }).result).toBe("Not asked");
  });
});

describe("bars and time text", () => {
  it("scales bars to the slowest step and leaves steps that did not run empty", () => {
    const steps = vehicleSteps(event({ timings: { vehicle_ms: 100, plate_ms: 50, ocr_ms: null, backend_ms: 200, total_ms: 350 } }));
    expect(barShares(steps)).toEqual([0.5, 0.25, null, 1]);
  });
  it("does not divide by zero", () => {
    const steps = vehicleSteps(event({ timings: { vehicle_ms: 0, plate_ms: 0, ocr_ms: 0, backend_ms: 0, total_ms: 0 } }));
    expect(barShares(steps)).toEqual([0, 0, 0, 0]);
  });
  it("shows milliseconds, switching to seconds from one second up", () => {
    expect(formatMs(null)).toBe("–");
    expect(formatMs(87)).toBe("87 ms");
    expect(formatMs(999)).toBe("999 ms");
    expect(formatMs(1500)).toBe("1.50 s");
  });
});
