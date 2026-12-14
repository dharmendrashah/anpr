import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { detail, expectPlainWords, fakeApi, passedItem, passedSummary, renderAt } from "../test-utils";

const where = () => screen.getByTestId("where").textContent;

function passing(items = [passedItem("evt-1"), passedItem("evt-2")]) {
  return fakeApi({
    check: vi.fn(async () => ({ items, total: items.length, counts: { all: 9, needs_look: 5, checked: 3, wrong: 1, audit: 2 } })) as never,
  });
}

describe("Passed by backend", () => {
  it("is a side of the Check page and asks for the captures the backend found", async () => {
    const api = passing();
    renderAt("/check?side=passed", api);
    expect(await screen.findByRole("button", { name: "Passed by backend" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() =>
      expect(api.check).toHaveBeenCalledWith({
        hours: 168,
        source: "gate",
        view: "all",
        backend: "found",
        sort: "newest",
        limit: 25,
        offset: 0,
      }),
    );
    expect(api.edgePassed).toHaveBeenCalledWith({ hours: 168 });
  });

  it("says in one sentence what passed, over the whole period", async () => {
    renderAt("/check?side=passed", passing());
    expect(
      await screen.findByText(
        /12 exact and 2 partial matches in the last 7 days\. Typical whole pass 1\.07 s, of which the backend check is 851 ms\./,
      ),
    ).toBeInTheDocument();
    expect(screen.getByText(/A person checked 5 of the exact matches; 1 were marked not a front\./)).toBeInTheDocument();
    expectPlainWords();
  });

  it("names each model with its number, and an unlisted one as older, never by its id", async () => {
    const summary = passedSummary({
      models: [
        { task: "plate", model_id: "plate-6d51d47e50", answered: 16, exact: 12, times: { n: 14, median_ms: 64, p95_ms: 109 } },
        { task: "plate", model_id: "plate-3fe877059f", answered: 4, exact: 0, times: { n: 3, median_ms: 70, p95_ms: null } },
      ],
    });
    renderAt("/check?side=passed", fakeApi({ ...passing(), edgePassed: vi.fn(async () => summary) }));
    const row = (await screen.findByText("Plate finder v7")).closest("tr")!;
    expect(within(row).getByText("12 of 16 (75%)")).toBeInTheDocument();
    expect(within(row).getByText("64 ms")).toBeInTheDocument();
    expect(screen.getByText("Plate finder (older)")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/plate-3fe877059f|plate-6d51d47e50/);
  });

  it("lists each capture with its step times, a dash for a missing one", async () => {
    const odd = passedItem("evt-2");
    odd.event = { ...odd.event!, timings: { vehicle_ms: null, plate_ms: 60, ocr_ms: 70, backend_ms: 900, total_ms: 1100 } };
    renderAt("/check?side=passed", passing([passedItem("evt-1"), odd]));
    const rows = await screen.findAllByText("All digits");
    expect(rows).toHaveLength(2);
    const second = rows[1]!.closest("tr")!;
    expect(within(second).getAllByText("–").length).toBeGreaterThan(0);
  });

  it("shows what the controller did with each pass", async () => {
    const refused = passedItem("evt-2");
    refused.event = { ...refused.event!, handover: { outcome: "refused", note: "HTTP 409 for 47 s, then the vehicle left" } };
    const sent = passedItem("evt-1");
    sent.event = { ...sent.event!, handover: { outcome: "sent", note: "" } };
    renderAt("/check?side=passed", passing([sent, refused]));
    expect(await screen.findByText("Sent")).toBeInTheDocument();
    expect(screen.getByText("Refused: HTTP 409 for 47 s, then the vehicle left")).toBeInTheDocument();
  });

  it("puts one of the slowest 1 in 20 in bold, and nothing in bold without totals", async () => {
    const slow = passedItem("evt-1");
    slow.event = { ...slow.event!, timings: { vehicle_ms: 80, plate_ms: 60, ocr_ms: 70, backend_ms: 2500, total_ms: 3000 } };
    const first = renderAt("/check?side=passed", passing([slow]));
    const cell = (await screen.findByText("2.50 s")).closest("td")!;
    expect(cell).toHaveClass("font-bold");
    first.unmount();
    renderAt("/check?side=passed", fakeApi({ ...passing([slow]), edgePassed: vi.fn(async () => Promise.reject(new Error("down"))) }));
    expect(await screen.findByText(/Totals could not be loaded: down/)).toBeInTheDocument();
    expect((await screen.findByText("2.50 s")).closest("td")).not.toHaveClass("font-bold");
  });

  it("keeps the filters in the address and sends them to both reads", async () => {
    const api = passing();
    renderAt("/check?side=passed&gate=gate-01&q=18&hours=24&page=1", api);
    await waitFor(() =>
      expect(api.check).toHaveBeenCalledWith({
        device: "gate-01",
        q: "18",
        hours: 24,
        source: "gate",
        view: "all",
        backend: "found",
        sort: "newest",
        limit: 25,
        offset: 25,
      }),
    );
    expect(api.edgePassed).toHaveBeenCalledWith({ device: "gate-01", q: "18", hours: 24 });
  });

  it("changes the time from the filter", async () => {
    renderAt("/check?side=passed", passing());
    await userEvent.selectOptions(await screen.findByLabelText("Time"), "24");
    expect(where()).toContain("hours=24");
  });

  it("opens a capture by its address and walks the rows on screen", async () => {
    const api = passing([passedItem("evt-1"), passedItem("evt-2"), passedItem("evt-3")]);
    api.edgeEvent = vi.fn(async (id: string) => detail(id)) as never;
    renderAt("/check?side=passed&open=evt-2", api);
    await waitFor(() => expect(api.edgeEvent).toHaveBeenCalledWith("evt-2", expect.objectContaining({ neighbours: "0" })));
    expect(await screen.findByText("2 of 3")).toBeInTheDocument();
    const next = await screen.findByRole("button", { name: /Next/ });
    await waitFor(() => expect(next).toBeEnabled());
    await userEvent.click(next);
    expect(where()).toBe("/check?side=passed&open=evt-3");
    await waitFor(() => expect(api.edgeEvent).toHaveBeenCalledWith("evt-3", expect.anything()));
  });

  it("shows an empty period plainly and keeps the list when the totals fail", async () => {
    renderAt(
      "/check?side=passed",
      fakeApi({
        ...passing([]),
        edgePassed: vi.fn(async () =>
          passedSummary({ captures: 0, exact: 0, partial: 0, answered: 0, no_answer: 0, checked: 0, models: [] }),
        ),
      }),
    );
    expect(await screen.findByText(/No captures passed by the backend in this period/)).toBeInTheDocument();
    expect(screen.getByText("Nothing to show")).toBeInTheDocument();
  });
});
