import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { expect, vi } from "vitest";
import type { Api } from "./api/client";
import type { AgentDetail, AnalyticsView, CheckItem, DeviceStats, DeviceView, EventDetail, EventView, PassedSummary, SoftwareView, StepTimes, VehicleCounts } from "./api/types.gen";
import { ApiContext } from "./ApiContext";
import { ROUTES } from "./routes";

export const device = (id = "gate-01", over: Partial<DeviceView> = {}): DeviceView => ({
  id, name: "", gate: "WB01 in", enabled: true, online: true, created_at: "2026-12-01T00:00:00Z", last_seen_at: "2026-12-09T10:00:00Z",
  software_version: "1.0.1", release_version: "1.2.0", update_status: null, handover_status: null, controller: null, up_to_date: true,
  models: { plate: "plate-3fe877059f" }, queue_depth: 0, camera_status: { "cam-1": "ok" }, video: {}, site: null, site_today: null, ...over,
});

export const stats = (id = "gate-01", over: Partial<DeviceStats> = {}): DeviceStats => ({
  device_id: id, median_plate_width_px: 112, by_version: [{ camera_id: "cam-1", settings_version: 1, events: 6, mean_ocr_confidence: 0.9, median_plate_width_px: 112, checked: 2, right: 1 }], gate: "WB01 in", online: true, last_seen_at: null, events: 10, read: 8, held: 2, no_plate: 0, mean_ocr_confidence: 0.9,
  shaky_reads: 1, mean_latency_ms: 200, needs_look: 3, checked: 1, last_event_at: "2026-12-09T09:59:00Z", mean_vehicle_ms: 80, mean_plate_ms: 50,
  mean_ocr_ms: 60, mean_backend_ms: 300, mean_total_ms: 490, slowest_total_ms: 1200, verified: 5, not_found: 2, backend_problems: 1, unsent_pictures: 0, right: 0, ...over,
});

export const agentDetail = (over: Partial<AgentDetail> = {}): AgentDetail => ({
  device_id: "gate-01",
  health: { status: "green", reasons: [], agent: true },
  record: {
    id: "gate-01", received_at: "2026-12-09T10:00:00Z", clock_offset_s: 1.2, seen_ip: "203.0.113.9", console_seen_at: null, shell_until: null,
    report: {
      agent_version: "0.1.0", container_restarts_hour: 0, container_started_at: null, container_state: "running", cpu_load_pct: 30, cpu_temp_c: 51,
      disks: [{ path: "/", total_gb: 200, used_gb: 100 }], dns: ["8.8.8.8"], gate_image: "ghcr.io/x/anpr-edge:1.7.0", gateway: "172.19.22.1", gpu_load_pct: 12, gpu_temp_c: 50,
      hardware: "Jetson Orin Nano", hostname: "jetson-wb1",
      interfaces: [{ name: "eth0", up: true, mac: "aa:bb:cc:dd:ee:ff", addresses: ["172.19.22.40"] }],
      kernel: "5.15", os: "Ubuntu 22.04", power_mode: "15W", ram_total_mb: 7600, ram_used_mb: 3800, reboot_required: false, rtt_ms: { hub: 40 },
      sent_at: "2026-12-09T10:00:00Z", swap_total_mb: 0, swap_used_mb: 0, throttled: false, update_note: null, agent_note: null, update_state: null, uptime_s: 3600,
    },
  },
  ...over,
});

export const capture = (id = "evt-1", over: Partial<EventView> = {}): EventView => ({
  id, device_id: "gate-01", gate: "WB01 in", camera_id: "cam-1", captured_at: "2026-12-09T09:59:30Z", received_at: null, decision: "held",
  digits: "56880", letters: null, ocr_confidence: 0.43, vehicle_area: 0.36, plate_sharpness: 1.4, plate_width_px: 112, settings_version: 1, frames_seen: 16, agreeing_frames: 2, other_vehicles: 0,
  latency_ms: 211, handover: null, models: { plate: "plate-3fe877059f" }, software_version: "1.0.1", release_version: "1.2.0",
  detections: [
    { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.4, h: 0.5 }, confidence: 0.91, origin: "ai" },
    { class_id: 0, box: { cx: 0.5, cy: 0.7, w: 0.1, h: 0.05 }, confidence: 0.53, origin: "ai" },
  ],
  timings: { vehicle_ms: 72, plate_ms: 70, ocr_ms: 65, backend_ms: null, total_ms: 211 },
  verification: { status: "skipped", queried: null, match_type: null, matched_value: null, next_action: null, http_status: null, message: "not asked: the read was held" },
  image_uri: "gs://b/x.jpg", image_uploaded: true, plate_kind: null, image_url: "https://signed.example/x.jpg", review: null, reasons: ["held", "frames_disagree"], twin_of: null, image_id: null, exam: false, golden: false, proposal: null, frames: [], ...over,
});

export const checkItem = (over: Partial<CheckItem> = {}): CheckItem => ({
  kind: "gate", id: "evt-1", at: "2026-12-09T09:59:30Z", device: "gate-01", state: "needs_look", reasons: ["held"], plate: "56880", blind: false,
  golden: false, exam: false, image_id: null, image_url: "https://signed.example/x.jpg", queue: null, backend_confirmed: false, event: capture(), ...over,
});

const steps = (n: number, median_ms: number | null, p95_ms: number | null): StepTimes => ({ n, median_ms, p95_ms });

/** What the backend passed: 12 exact and 2 partial matches, one plate finder and one digit reader. */
export const passedSummary = (over: Partial<PassedSummary> = {}): PassedSummary => ({
  captures: 20, answered: 16, exact: 12, partial: 2, no_answer: 4, checked: 5, checked_not_front: 1,
  models: [
    { task: "plate", model_id: "plate-6d51d47e50", answered: 16, exact: 12, times: steps(14, 64, 109) },
    { task: "plate_digits", model_id: "plate_digits-d5b45bfa1f", answered: 16, exact: 12, times: steps(14, 78, 136) },
  ],
  steps: { vehicle: steps(14, 91, 125), plate: steps(14, 64, 109), digits: steps(14, 78, 136), backend: steps(14, 851, 1743), whole: steps(14, 1072, 2043) },
  ...over,
});

/** A gate capture the backend passed, with every step timed. */
export const passedItem = (id = "evt-1", over: Partial<CheckItem> = {}): CheckItem =>
  checkItem({
    id, state: "checked", reasons: [], backend_confirmed: true,
    event: capture(id, {
      decision: "read", digits: "56880",
      timings: { vehicle_ms: 80, plate_ms: 60, ocr_ms: 70, backend_ms: 900, total_ms: 1100 },
      verification: { status: "verified", queried: "56880", match_type: "ALL_DIGITS", matched_value: "56880", next_action: null, http_status: 200, message: "found" },
    }),
    ...over,
  });

export const detail = (id = "evt-1", over: Partial<EventDetail> = {}): EventDetail => ({
  ...capture(id), previous_id: null, next_id: "evt-2", position: 1, of: 3, ...over,
});

export const softwareView = (over: Partial<SoftwareView> = {}): SoftwareView => ({
  stable: "1.6.0",
  versions: [
    { version: "1.6.0", note: "last good", published_at: "2026-12-09T09:00:00Z", stable_since: "2026-12-09T09:30:00Z" },
    { version: "1.7.0", note: "veto only", published_at: "2026-12-10T09:00:00Z", stable_since: null },
  ],
  gates: [{ device_id: "gate-01", running: "1.6.0", target: null, follow_stable: false, effective: null, update_state: "idle", update_note: null }],
  ...over,
});

/** Counts that add up: `seen` and `read` are worked out from the parts. */
export const counts = (over: Partial<VehicleCounts> = {}): VehicleCounts => {
  const parts = { confirmed: 0, not_found: 0, rejected: 0, error: 0, unasked: 0, held: 0, no_plate: 0, ...over };
  const read = parts.confirmed + parts.not_found + parts.rejected + parts.error + parts.unasked;
  return { ...parts, read, seen: read + parts.held + parts.no_plate };
};

/** Three Oman days, 3 to 5 December 2026; the last is today and is not over. */
export const analytics = (over: Partial<AnalyticsView> = {}): AnalyticsView => {
  const days = [counts(), counts({ confirmed: 6, not_found: 2, rejected: 1, error: 1, held: 1, no_plate: 1 }), counts({ confirmed: 3, not_found: 1 })];
  const sum = (key: keyof VehicleCounts) => days.reduce((total, day) => total + day[key], 0);
  return {
    zone: "Asia/Muscat", grain: "day", first_day: "2026-12-03", last_day: "2026-12-05",
    totals: counts({ confirmed: sum("confirmed"), not_found: sum("not_found"), rejected: sum("rejected"), error: sum("error"), unasked: sum("unasked"), held: sum("held"), no_plate: sum("no_plate") }),
    buckets: days.map((day, i) => ({ ...day, start: `2026-12-0${3 + i}`, end: `2026-12-0${3 + i}`, partial: i === 2 })),
    groups: [],
    today: { today: days[2]!, yesterday: days[1]!, now: "2026-12-05T08:00:00Z" },
    cameras: [{ device_id: "gate-01", camera_id: "cam-1", gate: "WB01 in", online: true, last_capture_at: "2026-12-05T07:00:00Z" }],
    strip_unavailable: false, ...over,
  };
};

/** The page must not use the old names for models or the raw codes of the API. "Put back in use" is a button, not a state. */
export function expectPlainWords(): void {
  expect(document.body.textContent).not.toMatch(/champion|retired|\bmAP|(?<!back )\bin use\b|truck_front|plate_digits|plate_ocr/i);
}

export function fakeApi(extra: Partial<Api> = {}): Api {
  return {
    edgeDevices: vi.fn(async () => ({ items: [device()] })),
    agentHealth: vi.fn(async () => ({ items: [] })),
    agentDevice: vi.fn(async () => agentDetail()),
    software: vi.fn(async () => softwareView()),
    commands: vi.fn(async () => ({ items: [], shell_available: false, shell_until: null })),
    armShell: vi.fn(async () => ({ shell_until: null })),
    command: vi.fn(async (_device: string, id: string) => ({ id, device_id: "gate-01", kind: "run", text: "df -h", status: "queued", created_at: "2026-12-11T10:00:00Z", started_at: null, finished_at: null, exit_code: null, output: "" })),
    modelTypes: vi.fn(async () => ({ items: [] })),
    edgeStats: vi.fn(async () => ({ hours: 24, events: 10, by_decision: {}, devices: [stats()], releases: [{ release_version: "1.2.0", events: 10, checked: 4, right: 3 }] })),
    edgeAnalytics: vi.fn(async () => analytics()),
    edgePassed: vi.fn(async () => passedSummary()),
    models: vi.fn(async () => ({ items: [{ id: "plate-6d51d47e50", version: 7 }, { id: "plate_digits-d5b45bfa1f", version: 2 }] })) as never,
    edgeEvents: vi.fn(async () => ({ items: [capture()], total: 1, counts: { all: 12, needs_look: 3, checked: 1, wrong: 1 } })),
    edgeEvent: vi.fn(async () => detail()),
    check: vi.fn(async () => ({ items: [checkItem()], total: 1, counts: { all: 5, needs_look: 3, checked: 1, wrong: 1, audit: 0 } })),
    imageCounts: vi.fn(async () => ({ queues: { needs_plate: 113 }, devices: [] })),
    trainingTally: vi.fn(async () => ({ added_today: 4, waiting: 9, corrected: 2, checked_read: 6, front_negatives: 40, front_negatives_needed: 75, exam_images: 25 })),
    proposePlate: vi.fn(async (id: string) => ({ ...capture(id), proposal: { digits: "56880", letters: "KH", readable: true, confidence: 0.9, model: "gemini-x", proposed_at: "2026-12-09T10:00:00Z" } })),
    proposePlates: vi.fn(async () => ({ proposed: 3, failed: 0, left: 5 })),
    bulkReview: vi.fn(async (body: { ids: string[] }) => ({ done: body.ids.length, skipped: [] })),
    ...extra,
  } as unknown as Api;
}

function Where() {
  const { pathname, search } = useLocation();
  return <div data-testid="where">{pathname + search}</div>;
}

/** The real route table at an address, with a fake API. `where` shows the current address. */
export function renderAt(url: string, api: Api = fakeApi()) {
  return {
    api,
    ...render(
      <ApiContext.Provider value={api}>
        <MemoryRouter initialEntries={[url]}>
          <Where />
          <Routes>
            {ROUTES.map((route) => (
              <Route key={route.path} path={route.path} element={route.element} />
            ))}
          </Routes>
        </MemoryRouter>
      </ApiContext.Provider>,
    ),
  };
}
