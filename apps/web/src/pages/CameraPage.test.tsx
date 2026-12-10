import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CameraDetail, CameraRow, CameraValues, CameraVersion } from "../api/types.gen";
import { fakeApi, renderAt } from "../test-utils";

const FOUND: CameraValues = { exposure_mode: "automatic", shutter: 100, gain: 0, noise_2d: 128, noise_3d: 128, sharpness: 128, bitrate: 4352, shutter_slowest: 30, gain_max: 100, day_night: "day" };
const NIGHT: CameraValues = { ...FOUND, exposure_mode: "manual", shutter: 250, gain: 40 };
const limits = { shutter: { min: 30, max: 100000 }, gain: { min: 0, max: 100 }, shutter_slowest: { min: 30, max: 100000 }, gain_max: { min: 0, max: 100 }, noise_2d: { min: 0, max: 255 }, noise_3d: { min: 0, max: 255 }, sharpness: { min: 0, max: 255 }, bitrate: { min: 256, max: 16384 } };

const version = (n: number, values: CameraValues, over: Partial<CameraVersion> = {}): CameraVersion => ({
  version: n, values, note: n === 0 ? "As found" : "", created_by: n === 0 ? "gate" : "admin", created_at: "2026-12-10T10:00:00Z", copied_from: null,
  state: "applied", error: null, applied_at: "2026-12-10T10:00:00Z", expires_at: null, ...over,
});

const row = (over: Partial<CameraRow> = {}): CameraRow => ({
  device_id: "gate-01", gate: "WB01 in", camera_id: "cam-1", status: "applied", active_version: 0, pending_version: null, drift: [], reachable: true,
  last_error: null, last_change_at: "2026-12-10T10:00:00Z", last_change_by: "gate", last_change_note: "As found", ...over,
});

const detail = (over: Partial<CameraDetail> = {}): CameraDetail => ({
  camera: row(), active: FOUND, last_read: FOUND, versions: [version(0, FOUND)], limits, schedule: { paused: false, rows: [] }, switches: [], has_place: true, snapshot: null, snapshot_waiting: false, ...over,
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

  it("changes the slowest shutter and day/night mode, and leaves them out for an older gate", async () => {
    const saveCamera = vi.fn(async () => detail({ camera: row({ pending_version: 1, status: "applying" }) }));
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail()), saveCamera }));
    await userEvent.clear(await screen.findByLabelText("Slowest shutter allowed"));
    await userEvent.type(screen.getByLabelText("Slowest shutter allowed"), "500");
    await userEvent.selectOptions(screen.getByLabelText("Day/Night mode"), "automatic");
    await userEvent.click(screen.getByRole("button", { name: /Save as a new version \(2 changes\)/ }));
    expect(saveCamera).toHaveBeenCalledWith("gate-01", "cam-1", { values: { ...FOUND, shutter_slowest: 500, day_night: "automatic" }, note: "", base_version: 0 });
  });

  it("keeps the new settings blank when the gate has not reported them", async () => {
    const old: CameraValues = { ...FOUND, shutter_slowest: null, gain_max: null, day_night: null };
    const saveCamera = vi.fn(async () => detail());
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail({ active: old, last_read: old, versions: [version(0, old)] })), saveCamera }));
    expect(await screen.findByLabelText("Slowest shutter allowed")).toHaveValue("");
    await userEvent.selectOptions(screen.getByLabelText("Exposure"), "manual");
    await userEvent.click(screen.getByRole("button", { name: /Save as a new version \(1 change\)/ }));
    expect(saveCamera).toHaveBeenCalledWith("gate-01", "cam-1", { values: { ...old, exposure_mode: "manual" }, note: "", base_version: 0 });
  });

  it("fills in the night preset without saving anything", async () => {
    const saveCamera = vi.fn();
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail()), saveCamera }));
    await userEvent.click(await screen.findByRole("button", { name: "Fill in Night plate" }));
    expect(screen.getByLabelText("Gain")).toHaveValue("25");
    expect(screen.getByLabelText("Shutter")).toHaveValue("500");
    expect(screen.getByLabelText("Bitrate (Kbps)")).toHaveValue("6144");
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

describe("the schedule", () => {
  const applied = [version(1, NIGHT), version(0, FOUND)];

  it("saves rows with a clock time and a sunset offset", async () => {
    const saveSchedule = vi.fn(async () => detail());
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail({ versions: applied })), saveSchedule }));
    await userEvent.click(await screen.findByRole("button", { name: "Add a row" }));
    await userEvent.click(screen.getByRole("button", { name: "Add a row" }));
    await userEvent.selectOptions(screen.getByLabelText("Version, row 1"), "0");
    await userEvent.selectOptions(screen.getByLabelText("When, row 2"), "sunset");
    await userEvent.selectOptions(screen.getByLabelText("Version, row 2"), "1");
    await userEvent.clear(screen.getByLabelText("Offset in minutes, row 2"));
    await userEvent.type(screen.getByLabelText("Offset in minutes, row 2"), "-30");
    await userEvent.click(screen.getByRole("button", { name: "Save the schedule" }));
    expect(saveSchedule).toHaveBeenCalledWith("gate-01", "cam-1", {
      paused: false,
      rows: [
        { at: "clock", time: "06:00", offset_minutes: 0, version: 0 },
        { at: "sunset", time: null, offset_minutes: -30, version: 1 },
      ],
    });
  });

  it("refuses a bad time without calling the hub", async () => {
    const saveSchedule = vi.fn();
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail({ versions: applied })), saveSchedule }));
    await userEvent.click(await screen.findByRole("button", { name: "Add a row" }));
    await userEvent.clear(screen.getByLabelText("Time, row 1"));
    await userEvent.type(screen.getByLabelText("Time, row 1"), "6am");
    await userEvent.click(screen.getByRole("button", { name: "Save the schedule" }));
    expect(await screen.findByText("A time looks like 06:30.")).toBeInTheDocument();
    expect(saveSchedule).not.toHaveBeenCalled();
  });

  it("explains that sun rows need a place, and shows scheduled changes", async () => {
    const found = detail({ has_place: false, switches: [{ version: 1, at: "2026-12-10T14:00:00Z", ok: false, error: "gain stayed 0" }] });
    renderAt(URL, fakeApi({ camera: vi.fn(async () => found) }));
    expect(await screen.findByText(/Set the time zone and place of this gate/)).toBeInTheDocument();
    expect(screen.getByText("Scheduled: v1")).toBeInTheDocument();
    expect(screen.getByText("Failed: gain stayed 0")).toBeInTheDocument();
  });

  it("shows the hub's refusal", async () => {
    const saveSchedule = vi.fn(async () => {
      throw new Error("v7 has not been applied to this camera");
    });
    renderAt(URL, fakeApi({ camera: vi.fn(async () => detail({ versions: applied })), saveSchedule }));
    await userEvent.click(await screen.findByRole("button", { name: "Add a row" }));
    await userEvent.click(screen.getByRole("button", { name: "Save the schedule" }));
    expect(await screen.findByText(/v7 has not been applied/)).toBeInTheDocument();
  });

  it("asks for a picture and shows the one that came with its settings version", async () => {
    const asked = vi.fn(async () => detail({ snapshot_waiting: true }));
    const camera = vi.fn(async () => detail({ snapshot: { taken_at: "2026-12-10T10:00:00Z", settings_version: 3, error: null, url: "https://pics/cam-1.jpg" } }));
    renderAt(URL, fakeApi({ camera, askForPicture: asked }));
    expect(await screen.findByAltText("Latest picture from cam-1")).toHaveAttribute("src", "https://pics/cam-1.jpg");
    expect(screen.getByText(/settings v3/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Take a picture" }));
    expect(asked).toHaveBeenCalledWith("gate-01", "cam-1");
    expect(await screen.findByRole("button", { name: "Waiting for the gate" })).toBeDisabled();
  });

  it("shows why a picture could not be taken", async () => {
    const camera = vi.fn(async () => detail({ snapshot: { taken_at: "2026-12-10T10:00:00Z", settings_version: null, error: "The gate has no recent picture from this camera", url: null } }));
    renderAt(URL, fakeApi({ camera }));
    expect(await screen.findByText(/no recent picture/)).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
  });
});
