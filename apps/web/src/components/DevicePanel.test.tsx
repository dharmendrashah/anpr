import { screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { agentDetail, fakeApi, renderAt } from "../test-utils";

describe("Device tab", () => {
  it("opens from its address and shows the machine in tables", async () => {
    renderAt("/gates/gate-01/device");
    expect(await screen.findByText("Healthy")).toBeInTheDocument();
    expect(screen.getByText("jetson-wb1")).toBeInTheDocument();
    expect(screen.getByText("3800 of 7600 MB (50%)")).toBeInTheDocument();
    expect(screen.getByText("203.0.113.9")).toBeInTheDocument();
    const net = screen.getByRole("cell", { name: "eth0" }).closest("tr")!;
    expect(within(net).getByText("172.19.22.40")).toBeInTheDocument();
    expect(within(net).getByText("up")).toBeInTheDocument();
  });

  it("lists what is wrong, red first as the hub sends it", async () => {
    const api = fakeApi({
      agentDevice: vi.fn(async () => agentDetail({ health: { status: "red", agent: true, reasons: [{ level: "red", text: "the gate container is exited" }, { level: "amber", text: "memory is 92% used" }] } })),
    });
    renderAt("/gates/gate-01/device", api);
    expect(await screen.findByText("Down or wrong")).toBeInTheDocument();
    const rows = screen.getAllByRole("row").filter((r) => /container is exited|memory is 92/.test(r.textContent ?? ""));
    expect(rows.map((r) => r.textContent)).toEqual(["Redthe gate container is exited", "Ambermemory is 92% used"]);
  });

  it("says plainly when no agent has reported", async () => {
    const api = fakeApi({ agentDevice: vi.fn(async () => agentDetail({ record: null, health: { status: "green", reasons: [], agent: false } })) });
    renderAt("/gates/gate-01/device", api);
    expect(await screen.findByText(/The device agent has not reported for this gate/)).toBeInTheDocument();
  });

  it("shows the error when the hub cannot be asked", async () => {
    const api = fakeApi({ agentDevice: vi.fn(async () => Promise.reject(new Error("hub is down"))) });
    renderAt("/gates/gate-01/device", api);
    expect(await screen.findByText("hub is down")).toBeInTheDocument();
  });

  it("is one of the gate's tabs", async () => {
    renderAt("/gates/gate-01");
    expect(await screen.findByRole("link", { name: "Device" })).toHaveAttribute("href", "/gates/gate-01/device");
  });
});
