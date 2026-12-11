import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { device, fakeApi, renderAt, stats } from "../test-utils";

describe("Gates table", () => {
  it("has one row per gate with its status, what needs a look and its release", async () => {
    renderAt("/gates");
    const table = await screen.findByRole("table");
    const row = within(table).getAllByRole("row")[1]!;
    expect(within(row).getByText("WB01 in")).toBeInTheDocument();
    expect(within(row).getByText("gate-01")).toBeInTheDocument();
    expect(within(row).getByText("Online")).toBeInTheDocument();
    expect(within(row).getByText("3")).toBeInTheDocument();
    expect(within(row).getByText("80%")).toBeInTheDocument();
    expect(within(row).getByText("1.2.0")).toBeInTheDocument();
  });

  it("summarises the fleet in one sentence and offers the queue when something needs a look", async () => {
    renderAt("/gates");
    expect(await screen.findByText("1 gate, 1 online. 3 captures need a look.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the queue" })).toHaveAttribute("href", "/check?side=gate&view=needs-look");
  });

  it("says when nothing needs a look and leaves the queue button out", async () => {
    renderAt("/gates", fakeApi({ edgeStats: vi.fn(async () => ({ hours: 24, events: 0, by_decision: {}, releases: [], devices: [stats("gate-01", { needs_look: 0 })] })) }));
    expect(await screen.findByText("1 gate, 1 online. Nothing needs a look.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open the queue" })).not.toBeInTheDocument();
  });

  it("puts a gate that is down above the ones that are fine, and shows its camera problem", async () => {
    renderAt("/gates", fakeApi({
      edgeDevices: vi.fn(async () => ({ items: [device("fine"), device("down", { online: false, gate: "WB02 right", camera_status: { "cam-2": "no frames for 40 s" } })] })),
      edgeStats: vi.fn(async () => ({ hours: 24, events: 0, by_decision: {}, releases: [], devices: [stats("fine", { needs_look: 5 }), stats("down", { needs_look: 0 })] })),
    }));
    await screen.findByRole("table");
    const rows = screen.getAllByRole("row").slice(1);
    expect(within(rows[0]!).getByText("WB02 right")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("Offline")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("cam-2: no frames for 40 s")).toBeInTheDocument();
  });

  it("shows each gate's health and its first two reasons", async () => {
    const health = { status: "amber" as const, agent: true, reasons: [{ level: "amber" as const, text: "disk / is 90% full" }, { level: "amber" as const, text: "a reboot is needed" }, { level: "amber" as const, text: "third" }] };
    renderAt("/gates", fakeApi({ agentHealth: vi.fn(async () => ({ items: [{ device_id: "gate-01", health, report_at: "2026-12-09T10:00:00Z" }] })) }));
    await screen.findByText("Needs attention");
    const row = screen.getAllByRole("row")[1]!;
    expect(within(row).getByText("disk / is 90% full")).toBeInTheDocument();
    expect(within(row).queryByText("third")).not.toBeInTheDocument();
  });

  it("lists the gates even when the health call fails", async () => {
    renderAt("/gates", fakeApi({ agentHealth: vi.fn(async () => Promise.reject(new Error("no"))) }));
    expect(await screen.findByText("WB01 in")).toBeInTheDocument();
    expect(screen.queryByText("Healthy")).not.toBeInTheDocument();
  });

  it("flags a gate that runs an older model release", async () => {
    renderAt("/gates", fakeApi({ edgeDevices: vi.fn(async () => ({ items: [device("gate-01", { up_to_date: false })] })) }));
    expect(await screen.findByText("Behind")).toBeInTheDocument();
  });

  it("links a gate's name to its page and its count to that gate's captures", async () => {
    renderAt("/gates");
    expect(await screen.findByRole("link", { name: "WB01 in" })).toHaveAttribute("href", "/gates/gate-01");
    expect(screen.getByRole("link", { name: "3" })).toHaveAttribute("href", "/gates/gate-01/captures");
  });

  it("teaches what to do when there are no gates, and opens the add page", async () => {
    renderAt("/gates", fakeApi({ edgeDevices: vi.fn(async () => ({ items: [] })) }));
    expect(await screen.findByText(/No gates yet. Add the first one/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: /Add a gate/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/gates/new");
  });

  it("shows an error from the hub", async () => {
    renderAt("/gates", fakeApi({ edgeDevices: vi.fn(async () => Promise.reject(new Error("HTTP 500"))) }));
    expect(await screen.findByText("HTTP 500")).toBeInTheDocument();
  });
});
