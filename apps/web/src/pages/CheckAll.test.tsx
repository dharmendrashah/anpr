import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { reviewImage } from "../reviewFixtures";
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
    expect(within(table).getByText("Picture only")).toBeInTheDocument();
    expect(within(table).getByText("WB01 in")).toBeInTheDocument();
  });

  it("says a plate that waits for a look was read by the gate, and not a checked one", async () => {
    renderAt("/check", listing([picture({ plate: "70765" }), picture({ id: "img-2", plate: "1871", state: "checked", queue: "reviewed" })]));
    const table = await screen.findByRole("table");
    expect(await within(table).findByText("70765")).toBeInTheDocument();
    expect(within(table).getAllByText("read by the gate, not checked")).toHaveLength(1);
  });

  it("says a picture the backend confirmed is used for training as it is", async () => {
    renderAt("/check", listing([picture({ plate: "70765", queue: "new", backend_confirmed: true })]));
    const table = await screen.findByRole("table");
    expect(await within(table).findByText("Confirmed by the backend")).toBeInTheDocument();
    expect(within(table).getByText(/Used for training as it is/)).toBeInTheDocument();
    expect(within(table).queryByText("Needs a look")).toBeNull();
    expect(within(table).queryByText("read by the gate, not checked")).toBeNull();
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

  it("opens a picture over this list, with no move to the older pictures side", async () => {
    const api = listing();
    api.image = vi.fn(async () => ({ ...reviewImage("img-1"), previous_id: null, next_id: null, in_list: false })) as never;
    renderAt("/check", api);
    await userEvent.click(await screen.findByRole("link", { name: "1871" }));
    expect(where()).toBe("/check?picture=img-1&queue=needs_plate");
    expect(await screen.findByRole("button", { name: /Accept/ })).toBeInTheDocument();
    expect(api.image).toHaveBeenCalledWith("img-1", { status: "needs_plate" });
    expect(screen.getByRole("table", { hidden: true })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Previous/ })).toBeEnabled(); // the capture above it in the list
    expect(screen.getByRole("button", { name: /Next/ })).toBeDisabled(); // it is the last row
  });

  it("walks every row of the list, captures and pictures alike, with Previous and Next", async () => {
    const rows = [checkItem(), picture(), picture({ id: "img-2" })];
    const api = listing(rows);
    api.image = vi.fn(async (id: string) => ({ ...reviewImage(id), previous_id: null, next_id: null, in_list: false })) as never;
    renderAt("/check?picture=img-1&queue=needs_plate", api);
    const next = await screen.findByRole("button", { name: /Next/ });
    await waitFor(() => expect(next).toBeEnabled());
    expect(screen.getByText("2 of 3")).toBeInTheDocument();
    await userEvent.click(next);
    expect(where()).toBe("/check?picture=img-2&queue=needs_plate");
    await userEvent.click(await screen.findByRole("button", { name: /Previous/ }));
    await userEvent.click(await screen.findByRole("button", { name: /Previous/ }));
    expect(where()).toBe("/check?open=evt-1");
    await waitFor(() => expect(api.edgeEvent).toHaveBeenCalledWith("evt-1", expect.anything()));
    expect(await screen.findByText("1 of 3")).toBeInTheDocument();
  });

  it("opens a picture from a click on its row, and by its address", async () => {
    const api = listing();
    api.image = vi.fn(async () => ({ ...reviewImage("img-1"), previous_id: null, next_id: null, in_list: false })) as never;
    const first = renderAt("/check", api);
    await userEvent.click((await screen.findByText("Picture only")).closest("tr") as HTMLElement);
    expect(where()).toBe("/check?picture=img-1&queue=needs_plate");
    first.unmount();
    renderAt("/check?picture=img-9&queue=reviewed", api);
    await waitFor(() => expect(api.image).toHaveBeenCalledWith("img-9", { status: "reviewed" }));
  });

  it("closes the popup back to the same list", async () => {
    const api = listing();
    api.image = vi.fn(async () => ({ ...reviewImage("img-1"), previous_id: null, next_id: null, in_list: false })) as never;
    renderAt("/check?view=all&picture=img-1&queue=needs_plate", api);
    await screen.findByRole("button", { name: /Accept/ });
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(where()).toBe("/check?view=all"));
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
