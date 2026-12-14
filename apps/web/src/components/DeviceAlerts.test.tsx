import { render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { DeviceView } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { DeviceAlerts } from "./DeviceAlerts";

const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn() }));
vi.mock("sonner", () => ({ toast }));

const device = (over: Partial<DeviceView> = {}): DeviceView => ({
  id: "gate-01", name: "", gate: "WB01 in", enabled: true, online: false, created_at: "t", last_seen_at: null,
  software_version: "1.0.0", release_version: "1.2.0", update_status: null, handover_status: null, controller: null, up_to_date: true,
  models: { plate: "plate-bbb" }, queue_depth: 0, camera_status: {}, video: {}, site: null, site_today: null, ...over,
});

function watch(replies: (DeviceView[] | Error)[]) {
  const edgeDevices = vi.fn(async () => {
    const next = replies.length > 1 ? replies.shift()! : replies[0]!;
    if (next instanceof Error) throw next;
    return { items: next };
  });
  render(
    <ApiContext.Provider value={{ edgeDevices } as unknown as Api}>
      <DeviceAlerts pollMs={10} />
    </ApiContext.Provider>,
  );
  return edgeDevices;
}

afterEach(() => vi.clearAllMocks());

describe("DeviceAlerts", () => {
  it("pops up a message with the versions when a gate comes online", async () => {
    watch([[device()], [device({ online: true })]]);
    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(1));
    const [title, options] = toast.success.mock.calls[0] as [string, { description: string }];
    expect(title).toBe("gate-01 is online");
    expect(options.description).toContain("Software 1.0.0");
    expect(options.description).toContain("plate: plate-bbb");
  });

  it("does not announce a gate that was already online when the page opened", async () => {
    const calls = watch([[device({ online: true })]]);
    await waitFor(() => expect(calls.mock.calls.length).toBeGreaterThan(2));
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("warns when a gate goes offline", async () => {
    watch([[device({ online: true })], [device({ online: false })]]);
    await waitFor(() => expect(toast.warning).toHaveBeenCalledWith("gate-01 went offline", expect.objectContaining({ description: "Gate WB01 in" })));
  });

  it("carries on quietly when the hub cannot be reached for a moment", async () => {
    const calls = watch([[device()], new Error("HTTP 500"), [device({ online: true })]]);
    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(1));
    expect(calls.mock.calls.length).toBeGreaterThanOrEqual(3);
  });
});
