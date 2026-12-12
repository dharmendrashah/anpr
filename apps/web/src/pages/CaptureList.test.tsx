import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { capture, fakeApi, renderAt } from "../test-utils";

const lastQuery = (api: ReturnType<typeof fakeApi>) => (api.edgeEvents as ReturnType<typeof vi.fn>).mock.calls.at(-1)?.[0];

describe("capture table", () => {
  it("opens on what needs a look and asks the hub for exactly that", async () => {
    const { api } = renderAt("/check?side=gate");
    await screen.findByText("56880");
    expect(lastQuery(api)).toMatchObject({ view: "needs-look", hours: 168, sort: "newest", limit: 25, offset: 0 });
  });

  it("shows one row per capture with the read, the reasons in plain words, the gate and the backend", async () => {
    renderAt("/check?side=gate");
    const row = within(await screen.findByRole("table")).getAllByRole("row")[1]!;
    expect(within(row).getByRole("link", { name: "56880" })).toBeInTheDocument();
    expect(within(row).getByText("43% sure")).toBeInTheDocument();
    expect(within(row).getByText("camera v1")).toBeInTheDocument();
    expect(within(row).getByText("Unsure read")).toBeInTheDocument();
    expect(within(row).getByText("Frames disagree")).toBeInTheDocument();
    expect(within(row).getByText("WB01 in")).toBeInTheDocument();
    expect(within(row).getByText("Not asked")).toBeInTheDocument();
    expect(row.querySelector("img")).toHaveAttribute("src", "https://signed.example/x.jpg");
  });

  it("shows how many captures each view holds", async () => {
    renderAt("/check?side=gate");
    await screen.findByText("56880");
    expect(screen.getByRole("button", { name: /Needs a look\s*3/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /All\s*12/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Checked\s*1/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Corrected\s*1/ })).toBeInTheDocument();
  });

  it("keeps the filters in the address, so a link shows the same list", async () => {
    const { api } = renderAt("/check?side=gate&view=all&decision=held&backend=not_found&camera=cam-1&q=1871&sort=least-sure&hours=24&gate=gate-01&page=1");
    await screen.findByText("56880");
    expect(lastQuery(api)).toMatchObject({ view: "all", decision: "held", backend: "not_found", camera: "cam-1", q: "1871", sort: "least-sure", hours: 24, device: "gate-01", offset: 25 });
    expect(screen.getByRole("button", { name: /^All\d/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("puts a changed filter in the address and goes back to the first page", async () => {
    renderAt("/check?side=gate&page=2");
    await screen.findByText("56880");
    await userEvent.click(screen.getByRole("button", { name: /^All\d/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/check?side=gate&view=all");
    await userEvent.selectOptions(screen.getByLabelText("Result"), "held");
    expect(screen.getByTestId("where")).toHaveTextContent("/check?side=gate&view=all&decision=held");
  });

  it("filters by Oman dates, camera version and release from the address, and says so", async () => {
    const { api } = renderAt("/check?side=gate&view=all&from=2026-12-04&to=2026-12-04&version=2&release=1.3.0&backend=unasked&decision=not_read");
    await screen.findByText("56880");
    expect(lastQuery(api)).toMatchObject({ from: "2026-12-04", to: "2026-12-04", version: "2", release: "1.3.0", backend: "unasked", decision: "not_read" });
    expect(lastQuery(api)).not.toHaveProperty("hours");
    expect(screen.getByLabelText("Time")).toHaveDisplayValue("2026-12-04");
    expect(screen.getByLabelText("Backend")).toHaveDisplayValue("Not asked or no result");
    expect(screen.getByLabelText("Result")).toHaveDisplayValue("Seen, not read");
    expect(screen.getByTestId("narrowed")).toHaveTextContent("Only camera version 2, release 1.3.0.");
  });

  it("goes back to hours when a time window is picked, and clears version and release on request", async () => {
    renderAt("/check?side=gate&from=2026-12-04&to=2026-12-05&version=2&release=none");
    await screen.findByText("56880");
    expect(screen.getByTestId("narrowed")).toHaveTextContent("release unknown");
    await userEvent.click(within(screen.getByTestId("narrowed")).getByRole("button", { name: "Clear" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/check?side=gate&from=2026-12-04&to=2026-12-05");
    expect(screen.getByTestId("where")).not.toHaveTextContent("version");
    await userEvent.selectOptions(screen.getByLabelText("Time"), "24");
    expect(screen.getByTestId("where")).toHaveTextContent("/check?side=gate&hours=24");
    expect(screen.getByTestId("where")).not.toHaveTextContent("from");
  });

  it("carries the dates, version and release into the popup link", async () => {
    renderAt("/check?side=gate&view=all&from=2026-12-04&version=2");
    await userEvent.click(await screen.findByRole("link", { name: "56880" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/check?side=gate&view=all&from=2026-12-04&version=2&open=evt-1");
  });

  it("does not pass nonsense from a pasted link on to the hub", async () => {
    const { api } = renderAt("/check?side=gate&view=everything&sort=shuffle&decision=x&hours=7&page=-4");
    await screen.findByText("56880");
    expect(lastQuery(api)).toMatchObject({ view: "needs-look", sort: "newest", hours: 168, offset: 0 });
    expect(lastQuery(api)).not.toHaveProperty("decision");
  });

  it("searches by plate a moment after typing and keeps back-button history clean", async () => {
    const { api } = renderAt("/check?side=gate");
    await screen.findByText("56880");
    await userEvent.type(screen.getByLabelText("Plate"), "18 71");
    await waitFor(() => expect(lastQuery(api)).toMatchObject({ q: "18 71" }));
    expect(screen.getByTestId("where")).toHaveTextContent("q=18+71");
  });

  it("opens a capture with the filters carried along, so next and previous follow this list", async () => {
    renderAt("/check?side=gate&view=all&camera=cam-1");
    await userEvent.click(await screen.findByRole("link", { name: "56880" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/check?side=gate&view=all&camera=cam-1&open=evt-1");
  });

  it("pages through the list and says where it is", async () => {
    const api = fakeApi({ edgeEvents: vi.fn(async () => ({ items: [capture("a"), capture("b")], total: 60, counts: { all: 60, needs_look: 60, checked: 0, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 } })) });
    renderAt("/check?side=gate&page=1", api);
    expect(await screen.findByText("26 to 27 of 60")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Previous" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/check?side=gate");
    expect(screen.getByTestId("where")).not.toHaveTextContent("page");
  });

  it("disables Previous on the first page and Next on the last", async () => {
    renderAt("/check?side=gate");
    await screen.findByText("56880");
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("shows what a person did to a checked capture", async () => {
    const checked = capture("c", { review: { outcome: "corrected", checked_at: "t", plate: "56300", near_enough: null, not_front_kind: null, image_id: null, via: null }, reasons: [] });
    renderAt("/check?side=gate&view=checked", fakeApi({ edgeEvents: vi.fn(async () => ({ items: [checked], total: 1, counts: { all: 1, needs_look: 0, checked: 1, wrong: 1, audit: 0, audit_checked: 0, audit_wrong: 0 } })) }));
    expect(await screen.findByText("Corrected to 56300")).toBeInTheDocument();
  });

  it("marks a checked front with no close-or-far answer, and no other", async () => {
    const review = { checked_at: "t", plate: null, not_front_kind: null, image_id: null, via: null };
    const items = [
      capture("u", { digits: "111", review: { ...review, outcome: "right", near_enough: null }, reasons: [] }),
      capture("y", { digits: "222", review: { ...review, outcome: "right", near_enough: true }, reasons: [] }),
      capture("n", { digits: "333", review: { ...review, outcome: "right", near_enough: false }, reasons: [] }),
      capture("x", { digits: "444", review: { ...review, outcome: "not_front", near_enough: null }, reasons: [] }),
    ];
    renderAt("/check?side=gate&view=checked", fakeApi({ edgeEvents: vi.fn(async () => ({ items, total: 4, counts: { all: 4, needs_look: 0, checked: 4, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 } })) }));
    await screen.findByText("111");
    expect(screen.getAllByText("Close or far?")).toHaveLength(1);
    expect(within(screen.getByText("111").closest("tr") as HTMLElement).getByText("Close or far?")).toBeInTheDocument();
  });

  it("says it looks fine when nothing is wrong with a capture", async () => {
    renderAt("/check?side=gate&view=all", fakeApi({ edgeEvents: vi.fn(async () => ({ items: [capture("f", { reasons: [], decision: "read", ocr_confidence: 0.99 })], total: 1, counts: { all: 1, needs_look: 0, checked: 0, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 } })) }));
    expect(await screen.findByText("Looks fine")).toBeInTheDocument();
  });

  it("opens the audit view from the URL and shows how many are in it", async () => {
    const edgeEvents = vi.fn(async () => ({ items: [capture("a")], total: 1, counts: { all: 9, needs_look: 1, checked: 0, wrong: 0, audit: 4, audit_checked: 1, audit_wrong: 0 } }));
    renderAt("/check?side=gate&view=audit", fakeApi({ edgeEvents }));
    const tab = await screen.findByRole("button", { name: /Audit/ });
    expect(tab).toHaveAttribute("aria-pressed", "true");
    expect(tab).toHaveTextContent("4");
    expect(edgeEvents).toHaveBeenCalledWith(expect.objectContaining({ view: "audit" }));
  });

  it("asks for the audit in a repeatable random order, so a sample can be worked through", async () => {
    const { api } = renderAt("/check?side=gate");
    await userEvent.click(await screen.findByRole("button", { name: /Audit/ }));
    await waitFor(() => expect(lastQuery(api)).toMatchObject({ view: "audit", sort: "random", seed: "audit" }));
  });

  it("hides the read in the audit list until the truck is checked", async () => {
    const edgeEvents = vi.fn(async () => ({ items: [capture("a", { digits: "11111" })], total: 1, counts: { all: 1, needs_look: 1, checked: 0, wrong: 0, audit: 1, audit_checked: 0, audit_wrong: 0 } }));
    renderAt("/check?side=gate&view=audit", fakeApi({ edgeEvents }));
    expect(await screen.findByText("Type this plate")).toBeInTheDocument();
    expect(screen.queryByText("11111")).not.toBeInTheDocument();
  });

  it("has an empty state for each view that tells the person what to do", async () => {
    const none = fakeApi({ edgeEvents: vi.fn(async () => ({ items: [], total: 0, counts: { all: 0, needs_look: 0, checked: 0, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 } })) });
    const { unmount } = renderAt("/check?side=gate", none);
    expect(await screen.findByText("Nothing needs a look. The gates are reading well.")).toBeInTheDocument();
    unmount();
    renderAt("/check?side=gate&view=all", none);
    expect(await screen.findByText(/No captures match. Widen the time/)).toBeInTheDocument();
  });

  it("stays on one gate when it is shown inside that gate's page", async () => {
    const { api } = renderAt("/gates/gate-01/captures?gate=gate-99");
    await screen.findByText("56880");
    expect(lastQuery(api)).toMatchObject({ device: "gate-01" });
    expect(screen.queryByLabelText("Gate")).not.toBeInTheDocument();
  });

  it("shows an error from the hub", async () => {
    renderAt("/check?side=gate", fakeApi({ edgeEvents: vi.fn(async () => Promise.reject(new Error("HTTP 500"))) }));
    expect(await screen.findByText("HTTP 500")).toBeInTheDocument();
  });
});

describe("checking many at once", () => {
  const two = () =>
    fakeApi({
      edgeEvents: vi.fn(async () => ({ items: [capture("a", { digits: "111" }), capture("b", { digits: "222" })], total: 2, counts: { all: 2, needs_look: 2, checked: 0, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 } })),
      bulkReview: vi.fn(async () => ({ done: 1, skipped: [{ id: "b", reason: "the device read no digits" }] })),
    });

  it("shows nothing to do with a selection until a row is ticked", async () => {
    renderAt("/check?side=gate", two());
    await screen.findByText("111");
    expect(screen.queryByRole("button", { name: "Read is right (not close or far)" })).not.toBeInTheDocument();
  });

  it("sends the ticked captures with the chosen answer and says what was skipped and why", async () => {
    const api = two();
    renderAt("/check?side=gate", api);
    await screen.findByText("111");
    await userEvent.click(screen.getByLabelText("Select 111"));
    await userEvent.click(screen.getByLabelText("Select 222"));
    expect(screen.getByText("2 selected")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Read is right (not close or far)" }));
    expect(api.bulkReview).toHaveBeenCalledWith({ ids: ["a", "b"], action: "right" });
    expect(await screen.findByText(/Checked 1, skipped 1/)).toBeInTheDocument();
    expect(screen.getByText(/the device read no digits/)).toBeInTheDocument();
    expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
  });

  it("marks them not a front", async () => {
    const api = two();
    renderAt("/check?side=gate", api);
    await screen.findByText("111");
    await userEvent.click(screen.getByLabelText("Select all on this page"));
    await userEvent.click(screen.getByRole("button", { name: "Not a front" }));
    expect(api.bulkReview).toHaveBeenCalledWith({ ids: ["a", "b"], action: "not_front" });
  });

  it("marks them not a front with what they show", async () => {
    const api = two();
    renderAt("/check?side=gate", api);
    await screen.findByText("111");
    await userEvent.click(screen.getByLabelText("Select all on this page"));
    await userEvent.click(screen.getByRole("button", { name: "Rear of vehicle" }));
    expect(api.bulkReview).toHaveBeenCalledWith({ ids: ["a", "b"], action: "not_front", not_front_kind: "rear" });
  });

  it("filters by why a capture needs a look, from the address and from the menu", async () => {
    const { api } = renderAt("/check?side=gate&view=needs-look&reason=small_vehicle");
    await screen.findByText("56880");
    expect(lastQuery(api)).toMatchObject({ reason: "small_vehicle" });
    expect(screen.getByLabelText("Why look")).toHaveDisplayValue("Vehicle far away");
  });

  it("asks only for checked fronts with no close-enough answer when told to", async () => {
    const { api } = renderAt("/check?side=gate&view=checked&near=unanswered");
    await screen.findByText("56880");
    expect(lastQuery(api)).toMatchObject({ near: "unanswered" });
    expect(screen.getByLabelText("Close enough?")).toHaveDisplayValue("Not answered");
  });

  it("shows only the exam when told to", async () => {
    const { api } = renderAt("/check?side=gate&view=checked&exam=1");
    await screen.findByText("56880");
    expect(lastQuery(api)).toMatchObject({ exam: "1" });
    expect(screen.getByLabelText("Exam")).toHaveDisplayValue("Exam only");
  });

  it("ignores a near value it does not know", async () => {
    const { api } = renderAt("/check?side=gate&near=yes");
    await screen.findByText("56880");
    expect(lastQuery(api)).not.toHaveProperty("near");
  });

  it("ignores a reason it does not know", async () => {
    const { api } = renderAt("/check?side=gate&reason=boring");
    await screen.findByText("56880");
    expect(lastQuery(api)).not.toHaveProperty("reason");
  });

  it("does not open the capture when a tick box is clicked", async () => {
    renderAt("/check?side=gate", two());
    await screen.findByText("111");
    await userEvent.click(screen.getByLabelText("Select 111"));
    expect(screen.getByTestId("where")).toHaveTextContent("/check?side=gate");
    expect(screen.getByTestId("where")).not.toHaveTextContent("/captures/a");
  });

  it("clears the ticks when the filter changes", async () => {
    renderAt("/check?side=gate", two());
    await screen.findByText("111");
    await userEvent.click(screen.getByLabelText("Select 111"));
    await userEvent.click(screen.getByRole("button", { name: /^All\d/ }));
    await waitFor(() => expect(screen.queryByText("1 selected")).not.toBeInTheDocument());
  });

  it("shows how much is added to training and how much waits for the next run", async () => {
    renderAt("/check?side=gate");
    const tally = await screen.findByTestId("training-tally");
    expect(tally).toHaveTextContent("Checks of gate captures today: 4");
    expect(tally).toHaveTextContent("Waiting for the next training run: 9");
    expect(tally).toHaveTextContent("Not-front pictures ready for the front finder: 40 of 75");
    expect(tally).toHaveTextContent("Set aside for the exam: 25");
  });
});

describe("the same truck seen by two cameras", () => {
  it("is noted on the second capture", async () => {
    renderAt("/check?side=gate", fakeApi({ edgeEvents: vi.fn(async () => ({ items: [capture("b", { twin_of: "a" })], total: 1, counts: { all: 1, needs_look: 1, checked: 0, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 } })) }));
    expect(await screen.findByText(/Same truck as the other camera saw/)).toBeInTheDocument();
  });

  it("can be hidden, asking the hub for the first camera only, and the choice lives in the address", async () => {
    const { api } = renderAt("/check?side=gate&twins=hide");
    await screen.findByText("56880");
    expect(lastQuery(api)).toMatchObject({ dedupe: "1" });
    expect(screen.getByLabelText("Same truck")).toHaveValue("hide");
  });

  it("keeps the same picture links when the list refreshes, so the browser does not download them again", async () => {
    let n = 0;
    const edgeEvents = vi.fn(async (_query?: { limit?: number }) => ({ items: [{ ...capture(), image_url: `https://signed.example/x.jpg?sig=${++n}` }], total: 1, counts: { all: 1, needs_look: 1, checked: 0, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 } }));
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      renderAt("/check?side=gate", fakeApi({ edgeEvents }));
      await vi.waitFor(() => expect(document.querySelector("img")).not.toBeNull());
      const first = document.querySelector("img")?.getAttribute("src");
      await vi.advanceTimersByTimeAsync(31000);
      // the Check page's own counts line asks for one row; only the list's calls count here
      expect(edgeEvents.mock.calls.filter(([query]) => query?.limit !== 1)).toHaveLength(2);
      expect(document.querySelector("img")?.getAttribute("src")).toBe(first);
    } finally {
      vi.useRealTimers();
    }
  });
});


describe("asking Gemini for suggestions", () => {
  it("reads a batch and says how many are still waiting", async () => {
    const { api } = renderAt("/check?side=gate");
    await screen.findAllByRole("row");
    await userEvent.click(screen.getByRole("button", { name: "Ask Gemini to read 30 more" }));
    expect(api.proposePlates).toHaveBeenCalledWith({ limit: 30 });
    expect(await screen.findByText("Read 3. 5 more waiting.")).toBeInTheDocument();
  });

  it("shows the hub's refusal instead of a result", async () => {
    renderAt("/check?side=gate", fakeApi({ proposePlates: vi.fn(async () => { throw new Error("this hub has no vision model set up"); }) }));
    await screen.findAllByRole("row");
    await userEvent.click(screen.getByRole("button", { name: "Ask Gemini to read 30 more" }));
    expect(await screen.findByText("this hub has no vision model set up")).toBeInTheDocument();
  });
});
