import { describe, expect, it } from "vitest";
import type { DeviceStats, DeviceView } from "../api/types.gen";
import { byAttention, fleetRows, summarise } from "./fleet";

const device = (id: string, over: Partial<DeviceView> = {}): DeviceView => ({
  id, name: "", gate: id.toUpperCase(), enabled: true, online: true, created_at: "t", last_seen_at: "t", software_version: "1.0.1",
  release_version: "1.2.0", update_status: null, handover_status: null, controller: null, up_to_date: true, models: {}, queue_depth: 0, camera_status: { c1: "ok" }, video: {}, site: null, site_today: null, ...over,
});
const stat = (id: string, over: Partial<DeviceStats> = {}): DeviceStats => ({
  device_id: id, median_plate_width_px: null, by_version: [], gate: id, online: true, last_seen_at: null, events: 10, read: 8, held: 2, no_plate: 0, mean_ocr_confidence: 0.9, shaky_reads: 0,
  mean_latency_ms: 200, needs_look: 0, checked: 0, last_event_at: null, mean_vehicle_ms: null, mean_plate_ms: null, mean_ocr_ms: null,
  mean_backend_ms: null, mean_total_ms: null, slowest_total_ms: null, verified: 0, not_found: 0, backend_problems: 0, unsent_pictures: 0, right: 0, ...over,
});

describe("fleet rows", () => {
  it("join each gate with its figures and work out its status", () => {
    const rows = fleetRows([device("a"), device("b", { online: false }), device("c", { enabled: false })], [stat("a")]);
    expect(rows.map((r) => r.status)).toEqual(["online", "offline", "disabled"]);
    expect(rows[0]?.readShare).toBe(0.8);
    expect(rows[1]?.stats).toBeNull();
    expect(rows[1]?.readShare).toBeNull();
  });

  it("list the cameras that are not fine", () => {
    const [row] = fleetRows([device("a", { camera_status: { c1: "ok", c2: "no frames for 40 s" } })], []);
    expect(row?.cameraProblems).toEqual(["c2: no frames for 40 s"]);
  });

  it("have no read share for a gate that reported nothing", () => {
    expect(fleetRows([device("a")], [stat("a", { events: 0, read: 0 })])[0]?.readShare).toBeNull();
  });
});

describe("fleet summary and order", () => {
  const rows = fleetRows(
    [device("calm"), device("busy"), device("down", { online: false })],
    [stat("calm", { needs_look: 1 }), stat("busy", { needs_look: 9 }), stat("down", { needs_look: 0 })],
  );

  it("counts gates, online gates and what needs a look", () => {
    expect(summarise(rows)).toEqual({ gates: 3, online: 2, needsLook: 10 });
  });

  it("puts what needs attention first: offline gates, then the most to look at", () => {
    expect(byAttention(rows).map((r) => r.device.id)).toEqual(["down", "busy", "calm"]);
  });

  it("does not change the order it was given", () => {
    const before = rows.map((r) => r.device.id);
    byAttention(rows);
    expect(rows.map((r) => r.device.id)).toEqual(before);
  });
});
