import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { analytics, fakeApi, renderAt } from "../test-utils";

const lastQuery = (api: ReturnType<typeof fakeApi>) => (api.edgeAnalytics as ReturnType<typeof vi.fn>).mock.calls.at(-1)?.[0];
const where = () => screen.getByTestId("where").textContent;

describe("capture analytics page", () => {
  it("opens on seven days and shows plates read, confirmed and the plain line about the backend", async () => {
    const { api } = renderAt("/captures/analytics");
    await screen.findByTestId("big-read");
    expect(lastQuery(api)).toEqual({ range: "7d" });
    expect(screen.getByTestId("big-read")).toHaveTextContent("14");
    expect(screen.getByTestId("big-confirmed")).toHaveTextContent("9");
    expect(screen.getByTestId("range-rate")).toHaveTextContent("9 of 14 read were confirmed (too few reads).");
    expect(screen.getByText("Confirmed means the backend knew the plate.")).toBeInTheDocument();
  });

  it("is not swallowed by the capture page of the same path", async () => {
    renderAt("/captures/analytics");
    await screen.findByTestId("big-read");
    expect(screen.queryByText(/Capture not found/i)).not.toBeInTheDocument();
  });

  it("takes every filter from the address, so a pasted link shows the same numbers", async () => {
    const { api } = renderAt("/captures/analytics?from=2026-12-01&to=2026-12-03&gate=gate-01&camera=cam-1&backend=not_found&version=2&release=1.3.0&twins=show");
    await screen.findByTestId("big-read");
    expect(lastQuery(api)).toEqual({ from: "2026-12-01", to: "2026-12-03", gate: "gate-01", camera: "cam-1", backend: "not_found", version: "2", release: "1.3.0", twins: "show" });
    expect(screen.getByRole("button", { name: "Filters (6)" })).toBeInTheDocument();
  });

  it("changes the range in the address", async () => {
    const { api } = renderAt("/captures/analytics");
    await screen.findByTestId("big-read");
    await userEvent.click(screen.getByRole("button", { name: "30 days" }));
    await waitFor(() => expect(lastQuery(api)).toEqual({ range: "30d" }));
    expect(where()).toContain("range=30d");
  });

  it("opens the captures behind each number, with the same days and the first camera only", async () => {
    renderAt("/captures/analytics?gate=gate-01");
    await screen.findByTestId("big-read");
    expect(within(screen.getByTestId("big-read")).getByRole("link")).toHaveAttribute("href", "/captures?view=all&from=2026-12-03&to=2026-12-05&gate=gate-01&decision=read&twins=hide");
    expect(within(screen.getByTestId("big-confirmed")).getByRole("link")).toHaveAttribute("href", "/captures?view=all&from=2026-12-03&to=2026-12-05&gate=gate-01&backend=found&decision=read&twins=hide");
    const list = screen.getByRole("list", { name: "What the parts of a bar mean" });
    expect(within(list).getByRole("link", { name: "2" })).toHaveAttribute("href", expect.stringContaining("decision=not_read"));
  });

  it("opens the captures of one day from the table", async () => {
    renderAt("/captures/analytics");
    await screen.findByTestId("big-read");
    const table = screen.getAllByRole("table").find((t) => within(t).queryByText("Not known"))!;
    expect(within(table).getByRole("link", { name: "4 Dec" })).toHaveAttribute("href", "/captures?view=all&from=2026-12-04&to=2026-12-04&twins=hide");
  });

  it("sorts the table from the address", async () => {
    renderAt("/captures/analytics?sort=read-asc");
    await screen.findByTestId("big-read");
    const table = screen.getAllByRole("table").find((t) => within(t).queryByText("Not known"))!;
    const firstDay = within(table).getAllByRole("row")[1]!;
    expect(firstDay).toHaveTextContent("3 Dec");
    await userEvent.click(within(table).getByRole("button", { name: "Plates read" }));
    expect(where()).toContain("sort=read");
    expect(where()).not.toContain("read-asc");
  });

  it("tells the person when there is nothing to count", async () => {
    const empty = analytics({ totals: analytics().buckets[0]!, buckets: analytics().buckets.slice(0, 1) });
    renderAt("/captures/analytics", fakeApi({ edgeAnalytics: vi.fn(async () => empty) }));
    expect(await screen.findByText(/No captures on these days/)).toBeInTheDocument();
  });

  it("shows the error with a way to try again", async () => {
    const edgeAnalytics = vi.fn().mockRejectedValueOnce(new Error("choose at most 90 days")).mockResolvedValue(analytics());
    renderAt("/captures/analytics", fakeApi({ edgeAnalytics }));
    expect(await screen.findByText(/choose at most 90 days/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByTestId("big-read");
  });

  it("says so when the last week holds too many captures for the strip", async () => {
    renderAt("/captures/analytics", fakeApi({ edgeAnalytics: vi.fn(async () => analytics({ strip_unavailable: true })) }));
    expect(await screen.findByText(/too many captures to count here/)).toBeInTheDocument();
  });

  it("is linked from the capture list and from a gate's captures, with the gate kept", async () => {
    renderAt("/captures?gate=gate-01");
    expect(await screen.findByRole("link", { name: "Analytics" })).toHaveAttribute("href", "/captures/analytics?gate=gate-01");
  });
});
