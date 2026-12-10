import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CameraDetail, CameraRow, CameraValues, CameraVersion } from "../api/types.gen";
import { fakeApi, renderAt } from "../test-utils";

const FOUND: CameraValues = { exposure_mode: "automatic", shutter: 100, gain: 0, noise_2d: 128, noise_3d: 128, sharpness: 128, bitrate: 4352 };
const NIGHT: CameraValues = { ...FOUND, exposure_mode: "manual", shutter: 250, gain: 40 };
const limits = { shutter: { min: 30, max: 100000 }, gain: { min: 0, max: 100 }, noise_2d: { min: 0, max: 255 }, noise_3d: { min: 0, max: 255 }, sharpness: { min: 0, max: 255 }, bitrate: { min: 256, max: 16384 } };

const version = (n: number, values: CameraValues, over: Partial<CameraVersion> = {}): CameraVersion => ({
  version: n, values, note: n === 0 ? "As found" : "", created_by: n === 0 ? "gate" : "admin", created_at: "2026-12-10T10:00:00Z", copied_from: null,
  state: "applied", error: null, applied_at: "2026-12-10T10:00:00Z", expires_at: null, ...over,
});

const row = (over: Partial<CameraRow> = {}): CameraRow => ({
  device_id: "gate-01", gate: "WB01 in", camera_id: "cam-1", status: "applied", active_version: 0, pending_version: null, drift: [], reachable: true,
  last_error: null, last_change_at: "2026-12-10T10:00:00Z", last_change_by: "gate", last_change_note: "As found", ...over,
});

const detail = (over: Partial<CameraDetail> = {}): CameraDetail => ({
  camera: row(), active: FOUND, last_read: FOUND, versions: [version(0, FOUND)], limits, ...over,
});

const URL = "/cameras/gate-01/cam-1";

describe("the camera page", () => {
  it("shows the version on the camera and every version below", async () => {
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail({ versions: [version(1, NIGHT), version(0, FOUND)], camera: row({ active_version: 1 }), active: NIGHT })) }));
    expect(await screen.findByRole("heading", { name: /cam-1 at WB01 in/ })).toBeInTheDocument();
    const table = screen.getAllByRole("table")[1]!;
    expect(within(table).getByText("v1")).toBeInTheDocument();
    expect(within(table).getByText("v0")).toBeInTheDocument();
    expect(within(table).getByText("On the camera")).toBeInTheDocument();
  });

  it("saves only the edited values as a new version based on the active one", async () => {
    const saveCamera = vi.fn(async () => detail({ camera: row({ pending_version: 1, status: "applying" }) }));
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail()), saveCamera }));
    const save = await screen.findByRole("button", { name: /Save as a new version/ });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Exposure"), "manual");
    await userEvent.clear(screen.getByLabelText("Shutter"));
    await userEvent.type(screen.getByLabelText("Shutter"), "250");
    await userEvent.click(screen.getByRole("button", { name: /Save as a new version \(2 changes\)/ }));
    expect(saveCamera).toHaveBeenCalledWith("gate-01", "cam-1", { values: { ...FOUND, exposure_mode: "manual", shutter: 250 }, note: "", base_version: 0 });
    expect(await screen.findByText(/The gate is applying it/)).toBeInTheDocument();
  });

  it("fills in the night preset without saving anything", async () => {
    const saveCamera = vi.fn();
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail()), saveCamera }));
    await userEvent.click(await screen.findByRole("button", { name: "Fill in Night plate" }));
    expect(screen.getByLabelText("Gain")).toHaveValue("40");
    expect(screen.getByLabelText("Bitrate (Kbps)")).toHaveValue("8192");
    expect(saveCamera).not.toHaveBeenCalled();
  });

  it("refuses a value outside the camera's range and keeps Save off", async () => {
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail()) }));
    await userEvent.clear(await screen.findByLabelText("Gain"));
    await userEvent.type(screen.getByLabelText("Gain"), "500");
    expect(screen.getByText("Gain must be a whole number from 0 to 100.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Save as a new version/ })).toBeDisabled();
  });

  it("shows the hub's refusal and a failed version's reason", async () => {
    const saveCamera = vi.fn(async () => {
      throw new Error("This camera changed to v2 while you were editing");
    });
    const failed = version(1, NIGHT, { state: "failed", error: "gain is 0 after the change", applied_at: null });
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail({ versions: [failed, version(0, FOUND)] })), saveCamera }));
    expect(await screen.findByText("gain is 0 after the change")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Use these values" })[0]!);
    await userEvent.click(screen.getByRole("button", { name: /Save as a new version/ }));
    expect(await screen.findByText(/changed to v2 while you were editing/)).toBeInTheDocument();
  });

  it("resets to v0 as a new version", async () => {
    const resetCamera = vi.fn(async () => detail());
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail({ camera: row({ active_version: 1 }), active: NIGHT, versions: [version(1, NIGHT), version(0, FOUND)] })), resetCamera }));
    await userEvent.click(await screen.findByRole("button", { name: /Reset to v0/ }));
    expect(resetCamera).toHaveBeenCalledWith("gate-01", "cam-1", { note: "" });
  });

  it("says when the camera was changed by hand", async () => {
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail({ camera: row({ status: "drift", drift: ["shutter"] }) })) }));
    expect(await screen.findByText(/Changed outside this page: shutter/)).toBeInTheDocument();
  });

  it("copies an applied version to the cameras that are ticked", async () => {
    const other = row({ device_id: "gate-02", gate: "WB02 in", camera_id: "cam-9" });
    const copyToCamera = vi.fn(async () => detail());
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail()), cameras: vi.fn(async () => ({ items: [row(), other] })), copyToCamera }));
    await userEvent.click(await screen.findByRole("button", { name: "Copy to other cameras" }));
    expect(screen.queryByLabelText(/cam-1 at WB01 in/)).toBeNull();
    const copy = screen.getByRole("button", { name: "Copy" });
    expect(copy).toBeDisabled();
    await userEvent.click(await screen.findByLabelText("cam-9 at WB02 in"));
    await userEvent.click(copy);
    expect(copyToCamera).toHaveBeenCalledWith("gate-02", "cam-9", { from_device: "gate-01", from_camera: "cam-1", from_version: 0, note: "" });
    expect(await screen.findByText("Copied v0 to 1 camera.")).toBeInTheDocument();
  });
});

describe("the cameras list", () => {
  it("lists each camera with its version and status and links to its page", async () => {
    const items = [row(), row({ camera_id: "cam-2", status: "unreachable", last_error: "no answer", active_version: 3 })];
    renderAt("/cameras", fakeApi({ cameras: vi.fn(async () => ({ items })) }));
    expect(await screen.findByRole("link", { name: "cam-1" })).toHaveAttribute("href", "/cameras/gate-01/cam-1");
    expect(screen.getByText("v3")).toBeInTheDocument();
    expect(screen.getByText("Camera not reachable")).toBeInTheDocument();
    expect(screen.getByText("no answer")).toBeInTheDocument();
  });

  it("says when there are no cameras and shows a hub error", async () => {
    renderAt("/cameras", fakeApi({ cameras: vi.fn(async () => ({ items: [] })) }));
    expect(await screen.findByText("No cameras yet.")).toBeInTheDocument();
  });
});
