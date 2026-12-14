import { describe, expect, it } from "vitest";
import type { DeviceView } from "../api/types.gen";
import { changesSince, onlineMessage, presenceOf } from "./deviceEvents";

const device = (over: Partial<DeviceView> = {}): DeviceView => ({
  id: "gate-01", name: "", gate: "WB01 in", enabled: true, online: true, created_at: "t", last_seen_at: "t",
  software_version: "1.0.0", release_version: "1.2.0", update_status: null, handover_status: null, controller: null, up_to_date: true, models: { truck_front: "truck_front-aaa", plate: "plate-bbb", plate_digits: "plate_digits-ccc" },
  queue_depth: 0, camera_status: {}, video: {}, site: null, site_today: null, ...over,
});

describe("device presence", () => {
  it("announces nothing on the first look: it is only a baseline", () => {
    expect(changesSince(null, [device()])).toEqual({ cameOnline: [], wentOffline: [] });
  });

  it("announces a device that was offline and is now online, and one that is new and online", () => {
    const before = { "gate-01": false };
    expect(changesSince(before, [device(), device({ id: "gate-02" })]).cameOnline.map((d) => d.id)).toEqual(["gate-01", "gate-02"]);
  });

  it("announces a device that stopped being heard from", () => {
    expect(changesSince({ "gate-01": true }, [device({ online: false })]).wentOffline.map((d) => d.id)).toEqual(["gate-01"]);
  });

  it("says nothing while nothing changes, or for a new device that is still offline", () => {
    expect(changesSince({ "gate-01": true }, [device()])).toEqual({ cameOnline: [], wentOffline: [] });
    expect(changesSince({}, [device({ online: false })])).toEqual({ cameOnline: [], wentOffline: [] });
  });

  it("treats a disabled device as offline", () => {
    expect(changesSince({ "gate-01": true }, [device({ enabled: false })]).wentOffline).toHaveLength(1);
    expect(presenceOf([device({ enabled: false })])).toEqual({ "gate-01": false });
  });
});

describe("online message", () => {
  it("shows the gate, software, model release and each model", () => {
    const { title, lines } = onlineMessage(device());
    expect(title).toBe("gate-01 is online");
    expect(lines).toEqual([
      "Gate WB01 in", "Software 1.0.0", "Model release 1.2.0",
      "truck_front: truck_front-aaa", "plate: plate-bbb", "plate_digits: plate_digits-ccc",
    ]);
  });

  it("uses the friendly name, and says when the device has no release or is behind", () => {
    expect(onlineMessage(device({ name: "Weighbridge 1 in" })).title).toBe("Weighbridge 1 in is online");
    const fresh = onlineMessage(device({ software_version: null, release_version: null, models: {} }));
    expect(fresh.lines).toEqual(["Gate WB01 in", "Software unknown", "Model release none yet"]);
    expect(onlineMessage(device({ up_to_date: false })).lines[2]).toBe("Model release 1.2.0 (behind the released one)");
  });
});
