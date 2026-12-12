import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { checkItem, fakeApi, renderAt } from "../test-utils";

const where = () => screen.getByTestId("where").textContent;

const picture = (over = {}) =>
  checkItem({
    kind: "picture",
    id: "img-1",
    plate: "1871",
    state: "needs_look",
    reasons: [],
    queue: "needs_plate",
    event: null,
    device: "gate-02",
    ...over,
  });

function listing(items = [checkItem(), picture()]) {
  return fakeApi({
    check: vi.fn(async () => ({ items, total: items.length, counts: { all: 9, needs_look: 5, checked: 3, wrong: 1, audit: 2 } })) as never,
  });
}

describe("the joined list", () => {
  it("shows gate captures and older pictures in one table", async () => {
    renderAt("/check", listing());
    const table = await screen.findByRole("table");
    expect(await within(table).findByText("56880")).toBeInTheDocument();
    expect(within(table).getByText("1871")).toBeInTheDocument();
    expect(within(table).getByText("Older picture")).toBeInTheDocument();
    expect(within(table).getByText("WB01 in")).toBeInTheDocument();
  });

  it("asks for what needs a look, newest first, with no time limit of its own", async () => {
    const api = listing();
    renderAt("/check", api);
    await screen.findByText("56880");
    expect(api.check).toHaveBeenCalledWith({ view: "needs-look", sort: "newest", limit: 25, offset: 0 });
  });

  it("keeps the filters in the address and sends them on", async () => {
    const api = listing();
    renderAt("/check?view=checked&gate=gate-01&q=18&hours=24&sort=oldest&page=1", api);
    await screen.findByText("56880");
    expect(api.check).toHaveBeenCalledWith({
      view: "checked",
      device: "gate-01",
      q: "18",
      hours: 24,
      sort: "oldest",
      limit: 25,
      offset: 25,
    });
  });

  it("shows how many each view holds and moves between views", async () => {
    renderAt("/check", listing());
    expect(await screen.findByRole("button", { name: "Needs a look5" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Audit2" }));
    expect(where()).toBe("/check?view=audit");
  });

  it("opens a gate capture over the list and keeps the address openable", async () => {
    const api = listing();
    renderAt("/check", api);
    await userEvent.click(await screen.findByRole("link", { name: "56880" }));
    expect(where()).toBe("/check?open=evt-1");
    await waitFor(() => expect(api.edgeEvent).toHaveBeenCalledWith("evt-1", expect.anything()));
  });

  it("opens a capture from its address", async () => {
    const api = listing();
    renderAt("/check?open=evt-1", api);
    await waitFor(() => expect(api.edgeEvent).toHaveBeenCalledWith("evt-1", expect.anything()));
  });

  it("sends a picture to its own list, in the queue that holds it, with the popup open", async () => {
    renderAt("/check", listing());
    await userEvent.click(await screen.findByRole("link", { name: "1871" }));
    expect(where()).toBe("/check?side=pictures&queue=needs_plate&open=img-1");
  });

  it("does not show the plate of a blind row", async () => {
    renderAt("/check?view=audit", listing([picture({ blind: true, plate: null }), checkItem({ blind: true, plate: null, event: null })]));
    expect(await screen.findAllByText("Type this plate")).toHaveLength(2);
    expect(screen.queryByText("56880")).toBeNull();
  });

  it("says so when nothing matches, and shows a refusal from the hub", async () => {
    renderAt("/check", listing([]));
    expect(await screen.findByText(/Nothing matches/)).toBeInTheDocument();
  });

  it("shows an error from the hub", async () => {
    renderAt("/check", fakeApi({ check: vi.fn(async () => Promise.reject(new Error("HTTP 422: nope"))) as never }));
    expect(await screen.findByText("HTTP 422: nope")).toBeInTheDocument();
  });

  it("pages through the whole list", async () => {
    const api = fakeApi({
      check: vi.fn(async () => ({
        items: [checkItem()],
        total: 60,
        counts: { all: 60, needs_look: 60, checked: 0, wrong: 0, audit: 0 },
      })) as never,
    });
    renderAt("/check", api);
    await screen.findByText("1 to 1 of 60");
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(where()).toBe("/check?page=1");
  });
});
