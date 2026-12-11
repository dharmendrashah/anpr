import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearCaches } from "../lib/cache";
import { reviewTimer } from "../lib/reviewTimer";
import { reviewApi, reviewImage } from "../reviewFixtures";
import { renderAt } from "../test-utils";

const FRONT = { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.6, h: 0.7 }, confidence: 0.9, origin: "human" } as const;
const PLATE = { class_id: 0, box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.1 }, confidence: 0.9, origin: "human" } as const;

/** An auto-accepted image whose plate nobody typed: what the `needs_plate` queue holds. */
const noPlate = (id: string, over = {}) =>
  reviewImage(id, {
    status: "auto_accepted",
    plate_text: null,
    suggested_plate: "1568MH",
    annotations: [FRONT, PLATE],
    ...over,
  });

const OPEN = "/check?side=pictures&queue=needs_plate&open=a";
const where = () => screen.getByTestId("where");
const field = () => screen.getByLabelText("Plate number");

const realMatchMedia = window.matchMedia.bind(window);

function pointer(fine: boolean) {
  const real = realMatchMedia;
  vi.spyOn(window, "matchMedia").mockImplementation((query: string) => ({
    ...real(query),
    matches: fine && query.includes("fine"),
  }));
}

describe("plate-only layout and the plate field", () => {
  beforeEach(() => {
    sessionStorage.clear();
    clearCaches();
    reviewTimer.abandon();
    reviewTimer.reset("needs_plate");
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("opens a plate-missing image with the plate enlarged and no box editor", async () => {
    renderAt(OPEN, reviewApi([noPlate("a"), noPlate("b")]));
    expect(await screen.findByTestId("plate-zoom")).toBeInTheDocument();
    expect(screen.queryByTestId("box-surface")).not.toBeInTheDocument();
    expect(field()).toHaveValue("");
    expect(screen.getByRole("button", { name: /device's read 1568MH/ })).toBeInTheDocument();
  });

  it("`e` and the button open the full editor and the running sample is tagged full editor", async () => {
    const tag = vi.spyOn(reviewTimer, "setLayout");
    renderAt(OPEN, reviewApi([noPlate("a")]));
    await screen.findByTestId("plate-zoom");
    fireEvent.keyDown(window, { key: "e" });
    expect(await screen.findByTestId("box-surface")).toBeInTheDocument();
    expect(tag).toHaveBeenCalledWith("a", "full editor");
  });

  it("the Edit boxes button does the same as `e`", async () => {
    renderAt(OPEN, reviewApi([noPlate("a")]));
    await screen.findByTestId("plate-zoom");
    await userEvent.click(screen.getByRole("button", { name: /Edit boxes/ }));
    expect(await screen.findByTestId("box-surface")).toBeInTheDocument();
  });

  it("falls back to the full editor with no plate box", async () => {
    renderAt(OPEN, reviewApi([noPlate("a", { annotations: [FRONT] })]));
    expect(await screen.findByTestId("box-surface")).toBeInTheDocument();
  });

  it("falls back to the full editor with two fronts", async () => {
    renderAt(OPEN, reviewApi([noPlate("a", { annotations: [FRONT, FRONT, PLATE] })]));
    expect(await screen.findByTestId("box-surface")).toBeInTheDocument();
  });

  it("other queues open the full editor", async () => {
    renderAt("/check?side=pictures&open=a", reviewApi([noPlate("a", { status: "proposed", proposals: [FRONT, PLATE] })]));
    expect(await screen.findByTestId("box-surface")).toBeInTheDocument();
  });

  it("Tab fills the device read when the field is empty, and focus stays in the field", async () => {
    renderAt(OPEN, reviewApi([noPlate("a")]));
    await screen.findByTestId("plate-zoom");
    field().focus();
    await userEvent.tab();
    expect(field()).toHaveValue("1568MH");
    expect(field()).toHaveFocus();
  });

  it("Tab moves on as normal when something is typed, and Shift+Tab never fills", async () => {
    renderAt(OPEN, reviewApi([noPlate("a")]));
    await screen.findByTestId("plate-zoom");
    field().focus();
    await userEvent.tab({ shift: true });
    expect(field()).toHaveValue("");
    field().focus();
    await userEvent.type(field(), "77");
    await userEvent.tab();
    expect(field()).toHaveValue("77");
    expect(field()).not.toHaveFocus();
  });

  it("Tab does not fill when there is no device read", async () => {
    renderAt(OPEN, reviewApi([noPlate("a", { suggested_plate: null })]));
    await screen.findByTestId("plate-zoom");
    field().focus();
    await userEvent.tab();
    expect(field()).toHaveValue("");
    expect(field()).not.toHaveFocus();
  });

  it("the device read is never saved on its own", async () => {
    const api = reviewApi([noPlate("a")]);
    renderAt(OPEN, api);
    await screen.findByTestId("plate-zoom");
    fireEvent.keyDown(window, { key: "Enter" });
    expect(api.review).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: /Accept/ })).toBeDisabled();
  });

  it("Enter in the field accepts a typed plate and the next image opens", async () => {
    const api = reviewApi([noPlate("a"), noPlate("b")]);
    renderAt(OPEN, api);
    await screen.findByTestId("plate-zoom");
    await userEvent.type(field(), "4471{Enter}");
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("a", expect.objectContaining({ plate_text: "4471" })));
    await waitFor(() => expect(where()).toHaveTextContent("open=b"));
  });

  it("Esc in the field leaves it without closing; then `s` skips; Esc elsewhere closes", async () => {
    renderAt(OPEN, reviewApi([noPlate("a"), noPlate("b")]));
    await screen.findByTestId("plate-zoom");
    field().focus();
    await userEvent.keyboard("{Escape}");
    expect(where()).toHaveTextContent("open=a");
    expect(field()).not.toHaveFocus();
    await userEvent.keyboard("s");
    await waitFor(() => expect(where()).toHaveTextContent("open=b"));
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(where()).not.toHaveTextContent("open="));
  });

  it("letters typed into the field do nothing else", async () => {
    const api = reviewApi([noPlate("a"), noPlate("b")]);
    renderAt(OPEN, api);
    await screen.findByTestId("plate-zoom");
    await userEvent.type(field(), "sube");
    expect(field()).toHaveValue("SUBE");
    expect(where()).toHaveTextContent("open=a");
    expect(screen.queryByTestId("box-surface")).not.toBeInTheDocument();
  });

  it("`u` rejects outside the field and Cmd+U or Ctrl+U do nothing", async () => {
    const api = reviewApi([noPlate("a"), noPlate("b")]);
    renderAt(OPEN, api);
    await screen.findByTestId("plate-zoom");
    fireEvent.keyDown(window, { key: "u", metaKey: true });
    fireEvent.keyDown(window, { key: "u", ctrlKey: true });
    expect(api.review).not.toHaveBeenCalled();
    fireEvent.keyDown(window, { key: "u" });
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("a", expect.objectContaining({ unusable: true })));
  });

  it("`b` goes back after a save in the plate-only layout", async () => {
    renderAt(OPEN, reviewApi([noPlate("a"), noPlate("b")]));
    await screen.findByTestId("plate-zoom");
    await userEvent.type(field(), "4471{Enter}");
    await waitFor(() => expect(where()).toHaveTextContent("open=b"));
    field().blur();
    fireEvent.keyDown(window, { key: "b" });
    await waitFor(() => expect(where()).toHaveTextContent("open=a"));
  });

  it("the Cannot be read tick is in the plate-only layout and lets Accept through", async () => {
    const api = reviewApi([noPlate("a"), noPlate("b")]);
    renderAt(OPEN, api);
    await screen.findByTestId("plate-zoom");
    await userEvent.click(screen.getByLabelText(/Cannot be read/));
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("a", expect.objectContaining({ plate_unreadable: true })));
  });

  it("a saved plate is shown and never blanked", async () => {
    renderAt("/check?side=pictures&open=a", reviewApi([reviewImage("a", { plate_text: "283KH", suggested_plate: "1568MH" })]));
    await screen.findByAltText("vehicle frame");
    expect(field()).toHaveValue("283KH");
  });

  it("starts on the plate field with a pointer, and not on a phone", async () => {
    pointer(true);
    const { unmount } = renderAt(OPEN, reviewApi([noPlate("a")]));
    await screen.findByTestId("plate-zoom");
    await waitFor(() => expect(field()).toHaveFocus());
    unmount();
    pointer(false);
    renderAt(OPEN, reviewApi([noPlate("a")]));
    await screen.findByTestId("plate-zoom");
    expect(field()).not.toHaveFocus();
  });

  it("the plate zoom loading starts the stopwatch as a plate-only sample", async () => {
    const loaded = vi.spyOn(reviewTimer, "imageLoaded");
    const made: { onload: (() => void) | null; src: string }[] = [];
    vi.stubGlobal(
      "Image",
      class {
        onload: (() => void) | null = null;
        onerror: (() => void) | null = null;
        src = "";
        constructor() {
          made.push(this);
        }
      },
    );
    renderAt(OPEN, reviewApi([noPlate("a")]));
    await screen.findByTestId("plate-zoom");
    const mine = made.find((one) => one.src === "https://x/a.jpg");
    expect(mine).toBeDefined();
    mine?.onload?.();
    expect(loaded).toHaveBeenCalledWith("a", "needs_plate", "plate-only");
  });

  it("an exam image is read-only: no field, no Accept, Reject or golden, and its keys do nothing", async () => {
    const api = reviewApi([reviewImage("a", { exam: true, status: "reviewed", plate_text: "9999" }), reviewImage("b")]);
    renderAt("/check?side=pictures&open=a", api);
    await screen.findByAltText("vehicle frame");
    expect(screen.getByText(/Exam image: typed on the exam screens/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Plate number")).not.toBeInTheDocument();
    expect(screen.queryByText("9999")).not.toBeInTheDocument();
    for (const name of [/Accept/, /Reject/, /Send back/, /golden/]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    for (const key of ["Enter", "u", "Delete", "Backspace", "r", "1"]) fireEvent.keyDown(window, { key });
    expect(api.review).not.toHaveBeenCalled();
    expect(where()).toHaveTextContent("open=a");
    fireEvent.keyDown(window, { key: "s" });
    await waitFor(() => expect(where()).toHaveTextContent("open=b"));
  });

  it("an exam image's boxes cannot be drawn on", async () => {
    renderAt("/check?side=pictures&open=a", reviewApi([reviewImage("a", { exam: true, status: "reviewed", annotations: [FRONT, PLATE] })]));
    const surface = await screen.findByTestId("box-surface");
    surface.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1000, height: 500 }) as DOMRect;
    const before = screen.getAllByTestId("box").length;
    fireEvent.pointerDown(surface, { clientX: 50, clientY: 25, pointerId: 1 });
    fireEvent.pointerMove(surface, { clientX: 150, clientY: 100, pointerId: 1 });
    fireEvent.pointerUp(surface, { clientX: 150, clientY: 100, pointerId: 1 });
    expect(screen.getAllByTestId("box")).toHaveLength(before);
  });

  it("the chip button fills the field and puts the cursor back in it", async () => {
    pointer(true);
    renderAt(OPEN, reviewApi([noPlate("a")]));
    await screen.findByTestId("plate-zoom");
    await userEvent.click(screen.getByRole("button", { name: /device's read 1568MH/ }));
    expect(field()).toHaveValue("1568MH");
    expect(field()).toHaveFocus();
    expect(screen.queryByRole("button", { name: /device's read/ })).not.toBeInTheDocument();
  });

  it("Enter on a focused button acts for the button, not as Accept", async () => {
    const api = reviewApi([noPlate("a"), noPlate("b")]);
    renderAt(OPEN, api);
    await screen.findByTestId("plate-zoom");
    const chip = screen.getByRole("button", { name: /device's read/ });
    chip.focus();
    fireEvent.keyDown(chip, { key: "Enter" });
    expect(api.review).not.toHaveBeenCalled();
  });

  it("Enter in an empty field with no tick does nothing", async () => {
    const api = reviewApi([noPlate("a")]);
    renderAt(OPEN, api);
    await screen.findByTestId("plate-zoom");
    field().focus();
    await userEvent.keyboard("{Enter}");
    expect(api.review).not.toHaveBeenCalled();
  });

  it("Ctrl+Enter and Ctrl+Tab in the field do nothing", async () => {
    const api = reviewApi([noPlate("a")]);
    renderAt(OPEN, api);
    await screen.findByTestId("plate-zoom");
    await userEvent.type(field(), "4471");
    fireEvent.keyDown(field(), { key: "Enter", ctrlKey: true });
    fireEvent.keyDown(field(), { key: "Enter", metaKey: true });
    expect(api.review).not.toHaveBeenCalled();
    await userEvent.clear(field());
    fireEvent.keyDown(field(), { key: "Tab", ctrlKey: true });
    expect(field()).toHaveValue("");
  });

  it("Esc on the Cannot be read tick closes the popup", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt(OPEN, reviewApi([noPlate("a")]));
    await screen.findByTestId("plate-zoom");
    await userEvent.click(screen.getByLabelText(/Cannot be read/));
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(where()).not.toHaveTextContent("open="));
  });

  it("the next image opens with the cursor in its field", async () => {
    pointer(true);
    renderAt(OPEN, reviewApi([noPlate("a"), noPlate("b")]));
    await screen.findByTestId("plate-zoom");
    await userEvent.type(field(), "4471{Enter}");
    await waitFor(() => expect(where()).toHaveTextContent("open=b"));
    await waitFor(() => expect(field()).toHaveFocus());
    expect(field()).toHaveValue("");
  });

  it("accepting a saved plate without typing keeps it", async () => {
    const api = reviewApi([reviewImage("a", { status: "reviewed", plate_text: "283KH", annotations: [FRONT, PLATE] }), reviewImage("b")]);
    renderAt("/check?side=pictures&queue=reviewed&open=a", api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("a", expect.objectContaining({ plate_text: "283KH" })));
  });

  it("drawing a plate box on a front-only image does not swap the layout under the pointer", async () => {
    renderAt(OPEN, reviewApi([noPlate("a", { annotations: [FRONT] })]));
    const surface = await screen.findByTestId("box-surface");
    surface.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1000, height: 500 }) as DOMRect;
    fireEvent.pointerDown(surface, { clientX: 100, clientY: 50, pointerId: 1 });
    fireEvent.pointerMove(surface, { clientX: 300, clientY: 150, pointerId: 1 });
    fireEvent.pointerUp(surface, { clientX: 300, clientY: 150, pointerId: 1 });
    expect(screen.getByTestId("box-surface")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Edit boxes/ })).not.toBeInTheDocument();
  });

  it("an `e` before the plate picture loads still makes the sample a full-editor one", async () => {
    const made: { onload: (() => void) | null; src: string }[] = [];
    vi.stubGlobal(
      "Image",
      class {
        onload: (() => void) | null = null;
        onerror: (() => void) | null = null;
        src = "";
        constructor() {
          made.push(this);
        }
      },
    );
    const api = reviewApi([noPlate("a"), noPlate("b")]);
    renderAt(OPEN, api);
    await screen.findByTestId("plate-zoom");
    fireEvent.keyDown(window, { key: "e" });
    await screen.findByTestId("box-surface");
    made.find((one) => one.src === "https://x/a.jpg")?.onload?.();
    fireEvent.load(screen.getByAltText("vehicle frame"));
    await userEvent.type(field(), "4471{Enter}");
    await waitFor(() => expect(api.review).toHaveBeenCalled());
    await waitFor(() => expect(reviewTimer.samples("needs_plate").map((x) => x.layout)).toEqual(["full editor"]));
  });

  it("a plate-only save is stored as a plate-only sample", async () => {
    const made: { onload: (() => void) | null; src: string }[] = [];
    vi.stubGlobal(
      "Image",
      class {
        onload: (() => void) | null = null;
        onerror: (() => void) | null = null;
        src = "";
        constructor() {
          made.push(this);
        }
      },
    );
    renderAt(OPEN, reviewApi([noPlate("a"), noPlate("b")]));
    await screen.findByTestId("plate-zoom");
    made.find((one) => one.src === "https://x/a.jpg")?.onload?.();
    await userEvent.type(field(), "4471{Enter}");
    await waitFor(() => expect(reviewTimer.samples("needs_plate").map((x) => x.layout)).toEqual(["plate-only"]));
  });

  it("an audit-queue image is blind even after a save cleared its audit flag", async () => {
    renderAt(
      "/check?side=pictures&queue=audit&open=a",
      reviewApi([reviewImage("a", { status: "reviewed", audit_pending: false, plate_text: "9999", suggested_plate: "1568MH" })]),
    );
    await screen.findByAltText("vehicle frame");
    expect(field()).toHaveValue("");
    expect(screen.queryByRole("button", { name: /device's read/ })).not.toBeInTheDocument();
  });

  it("an audit image shows no device read and no saved plate", async () => {
    renderAt(
      "/check?side=pictures&queue=audit&open=a",
      reviewApi([reviewImage("a", { audit_pending: true, status: "auto_accepted", plate_text: "9999", suggested_plate: "1568MH" })]),
    );
    await screen.findByAltText("vehicle frame");
    expect(field()).toHaveValue("");
    expect(screen.queryByRole("button", { name: /device's read/ })).not.toBeInTheDocument();
  });
});
