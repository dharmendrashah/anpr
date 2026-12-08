import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { DeviceView, EdgeStats, EventView } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { Edge, percent, whenText } from "./Edge";

const device = (over: Partial<DeviceView> = {}): DeviceView => ({
  id: "gate-01",
  name: "",
  gate: "WB01 in",
  enabled: true,
  online: true,
  created_at: "2026-12-01T00:00:00Z",
  last_seen_at: "2026-12-09T10:00:00Z",
  software_version: "0.1.0",
  queue_depth: 3,
  models: { plate: "plate-3fe877059f" },
  camera_status: { "cam-1": "ok", "cam-2": "no frames for 40 s" },
  ...over,
});

const event = (over: Partial<EventView> = {}): EventView => ({
  id: "evt-1",
  device_id: "gate-01",
  gate: "WB01 in",
  camera_id: "cam-1",
  captured_at: "2026-12-09T09:59:30Z",
  received_at: "2026-12-09T10:00:00Z",
  decision: "read",
  digits: "1871",
  letters: "WA",
  ocr_confidence: 0.93,
  vehicle_area: 0.16,
  plate_sharpness: 1.8,
  frames_seen: 6,
  agreeing_frames: 5,
  other_vehicles: 0,
  latency_ms: 310,
  models: {},
  software_version: "0.1.0",
  detections: [],
  image_uri: "gs://b/x.jpg",
  image_uploaded: true,
  image_url: "https://signed.example/x.jpg",
  ...over,
});

const stats = (): EdgeStats => ({
  hours: 24,
  events: 5,
  by_decision: { read: 3, held: 1, no_plate: 1 },
  devices: [
    {
      device_id: "gate-01", gate: "WB01 in", online: true, last_seen_at: null, events: 5, read: 3, held: 1,
      no_plate: 1, mean_ocr_confidence: 0.8, shaky_reads: 2, mean_latency_ms: 312.4, unsent_pictures: 1,
    },
  ],
});

function show(extra: Partial<Api> = {}) {
  const api = {
    edgeDevices: vi.fn(async () => ({ items: [device()] })),
    edgeStats: vi.fn(async () => stats()),
    edgeEvents: vi.fn(async () => ({ items: [event()], total: 1 })),
    ...extra,
  } as unknown as Api;
  render(
    <ApiContext.Provider value={api}>
      <Edge />
    </ApiContext.Provider>,
  );
  return api;
}

describe("Gates page", () => {
  it("shows each device with its health, models and cameras", async () => {
    show();
    expect(await screen.findByText("Gate WB01 in · id gate-01")).toBeInTheDocument();
    expect(screen.getByText("Online")).toBeInTheDocument();
    expect(screen.getByText("plate-3fe877059f")).toBeInTheDocument();
    expect(screen.getByText("no frames for 40 s")).toBeInTheDocument();
    expect(screen.getByText("ok")).toBeInTheDocument();
  });

  it("marks a silent device offline and a switched-off one disabled", async () => {
    show({
      edgeDevices: vi.fn(async () => ({ items: [device({ online: false }), device({ id: "gate-02", enabled: false })] })),
    });
    expect(await screen.findByText("Offline")).toBeInTheDocument();
    expect(screen.getByText("Disabled")).toBeInTheDocument();
  });

  it("shows the figures for each gate, with a dash where there is nothing to average", async () => {
    show({
      edgeStats: vi.fn(async () => ({ ...stats(), devices: [{ ...stats().devices[0]!, mean_ocr_confidence: null, mean_latency_ms: null }] })),
    });
    const table = await screen.findByRole("table");
    const row = within(table).getAllByRole("row")[1]!;
    expect(within(row).getAllByText("–")).toHaveLength(2);
  });

  it("lists recent vehicles with their picture and read", async () => {
    show();
    expect(await screen.findByText("1871WA")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Vehicle at WB01 in" })).toHaveAttribute("src", "https://signed.example/x.jpg");
    expect(screen.getByText(/93% sure/)).toBeInTheDocument();
    expect(screen.getByText(/5 of 6 frames agree/)).toBeInTheDocument();
  });

  it("says so when the picture has not arrived or nothing was read", async () => {
    show({
      edgeEvents: vi.fn(async () => ({
        items: [event({ image_url: null, digits: null, letters: null, ocr_confidence: null, decision: "no_plate", frames_seen: 1 })],
        total: 1,
      })),
    });
    const card = (await screen.findByText("Picture not received yet")).parentElement as HTMLElement;
    expect(within(card).getByText("No plate")).toBeInTheDocument();
    expect(within(card).getByText("–")).toBeInTheDocument();
  });

  it("filters the vehicles by what the gate decided", async () => {
    const api = show();
    await screen.findByText("1871WA");
    await userEvent.click(screen.getByRole("button", { name: "Held" }));
    expect(screen.getByRole("button", { name: "Held" })).toHaveAttribute("aria-pressed", "true");
    await screen.findByText("1871WA");
    expect(api.edgeEvents).toHaveBeenLastCalledWith({ limit: 24, decision: "held" });
  });

  it("tells the person when nothing is registered or reported yet", async () => {
    show({
      edgeDevices: vi.fn(async () => ({ items: [] })),
      edgeEvents: vi.fn(async () => ({ items: [], total: 0 })),
      edgeStats: vi.fn(async () => ({ ...stats(), devices: [] })),
    });
    expect(await screen.findByText(/No gate devices yet/)).toBeInTheDocument();
    expect(screen.getByText("No vehicles reported in this time.")).toBeInTheDocument();
  });

  it("registers a device and shows its token once", async () => {
    const createDevice = vi.fn(async () => ({ device: device({ id: "gate-09" }), token: "tok-abcdefghijklmnopqrstuvwxyz" }));
    show({ createDevice });
    await userEvent.type(await screen.findByLabelText("Device id"), " gate-09 ");
    expect(screen.getByRole("button", { name: "Add device" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Gate"), "WB09 out");
    await userEvent.click(screen.getByRole("button", { name: "Add device" }));
    expect(createDevice).toHaveBeenCalledWith({ id: "gate-09", gate: "WB09 out" });
    expect(await screen.findByText("tok-abcdefghijklmnopqrstuvwxyz")).toBeInTheDocument();
    expect(screen.getByText("Token for gate-09")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByText("tok-abcdefghijklmnopqrstuvwxyz")).not.toBeInTheDocument();
  });

  it("shows the server's reason when registering fails", async () => {
    show({ createDevice: vi.fn(async () => Promise.reject(new Error("device gate-01 already exists"))) });
    await userEvent.type(await screen.findByLabelText("Device id"), "gate-01");
    await userEvent.type(screen.getByLabelText("Gate"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Add device" }));
    expect(await screen.findByText("device gate-01 already exists")).toBeInTheDocument();
  });

  it("switches a device off and on", async () => {
    const setDeviceEnabled = vi.fn(async () => device());
    show({ setDeviceEnabled });
    await userEvent.click(await screen.findByRole("button", { name: "Disable" }));
    expect(setDeviceEnabled).toHaveBeenCalledWith("gate-01", false);
  });

  it("replaces a token only after a second tap, and shows the new one once", async () => {
    const rotateDeviceToken = vi.fn(async () => ({ device: device(), token: "new-token-0123456789abcdef" }));
    show({ rotateDeviceToken });
    await userEvent.click(await screen.findByRole("button", { name: "New token" }));
    expect(rotateDeviceToken).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /Yes, the old token stops working/ }));
    expect(rotateDeviceToken).toHaveBeenCalledWith("gate-01");
    expect(await screen.findByText("new-token-0123456789abcdef")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New token" })).toBeInTheDocument();
  });

  it("shows an error from the hub instead of an empty page", async () => {
    show({ edgeDevices: vi.fn(async () => Promise.reject(new Error("HTTP 401"))) });
    expect(await screen.findByText("HTTP 401")).toBeInTheDocument();
  });
});

describe("formatting", () => {
  it("rounds sureness to whole percent and handles missing values", () => {
    expect(percent(0.934)).toBe("93%");
    expect(percent(null)).toBe("–");
    expect(whenText(null)).toBe("never");
    expect(whenText("2026-12-09T10:00:00Z")).not.toBe("never");
  });
});
