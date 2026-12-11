import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearCaches } from "../lib/cache";
import { reviewTimer } from "../lib/reviewTimer";
import { reviewApi, reviewImage } from "../reviewFixtures";
import { renderAt } from "../test-utils";

const FRONT = { class_id: 1, box: { cx: 0.4, cy: 0.4, w: 0.5, h: 0.6 }, confidence: 0.9, origin: "ai" } as const;
const PLATE = { class_id: 0, box: { cx: 0.4, cy: 0.5, w: 0.2, h: 0.1 }, confidence: 0.9, origin: "ai" } as const;
const REAR = { class_id: 2, box: { cx: 0.4, cy: 0.4, w: 0.5, h: 0.6 }, confidence: 0.8, origin: "ai" } as const;
const OPEN = "/check?side=pictures&open=a";

const proposed = (over = {}) =>
  reviewImage("a", { status: "proposed", plate_text: null, suggested_plate: null, proposals: [FRONT, PLATE], ...over });

const press = (key: string) => fireEvent.keyDown(window, { key });

describe("rear or side key", () => {
  beforeEach(() => {
    sessionStorage.clear();
    clearCaches();
    reviewTimer.abandon();
    reviewTimer.reset("proposed");
  });
  afterEach(() => vi.restoreAllMocks());

  it("`r` turns the AI's only vehicle box into a rear or side, Accept saves it without a plate", async () => {
    const api = reviewApi([proposed()]);
    renderAt(OPEN, api);
    await screen.findByTestId("box-surface");
    press("r");
    expect(await screen.findByTestId("rear-tag")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Changed to rear or side");
    press("Enter");
    await waitFor(() => expect(api.review).toHaveBeenCalled());
    const body = vi.mocked(api.review).mock.calls[0]?.[1];
    expect(body?.annotations.map((a) => a.class_id).sort()).toEqual([0, 2]);
    expect(body?.plate_text).toBeUndefined();
  });

  it("`r` twice puts it back", async () => {
    renderAt(OPEN, reviewApi([proposed()]));
    await screen.findByTestId("box-surface");
    press("r");
    press("r");
    expect(screen.queryByTestId("rear-tag")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Changed back to front");
  });

  it("with no vehicle box `r` arms a drag and Esc stops it without closing the popup", async () => {
    renderAt(OPEN, reviewApi([proposed({ proposals: [PLATE] })]));
    await screen.findByTestId("box-surface");
    press("r");
    expect(screen.getByRole("status")).toHaveTextContent("Drawing rear/side");
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    expect(screen.getByTestId("where")).toHaveTextContent("open=a");
  });

  it("warns before a rear-only save removes a typed plate", async () => {
    renderAt(OPEN, reviewApi([proposed({ plate_text: "1871", golden: true, proposals: [REAR] })]));
    await screen.findByTestId("box-surface");
    expect(screen.getByRole("alert")).toHaveTextContent("the typed plate, the golden flag");
  });

  it("a rear or side on a front blocks Accept", async () => {
    renderAt(OPEN, reviewApi([proposed({ proposals: [FRONT, REAR, PLATE] })]));
    await screen.findByTestId("box-surface");
    expect(screen.getByRole("alert")).toHaveTextContent("must not overlap a front");
    expect(screen.getByRole("button", { name: /Accept/ })).toBeDisabled();
  });

  it("the Rear or side button does what `r` does", async () => {
    renderAt(OPEN, reviewApi([proposed()]));
    await screen.findByTestId("box-surface");
    await userEvent.click(screen.getByRole("button", { name: /Rear or side/ }));
    expect(await screen.findByTestId("rear-tag")).toBeInTheDocument();
  });
});

const HUMAN_FRONT = { ...FRONT, origin: "human" } as const;
const WEAK_PLATE = { ...PLATE, confidence: 0.2, box: { cx: 0.85, cy: 0.9, w: 0.1, h: 0.05 } } as const;

describe("rear or side key, prompts and the converted flag", () => {
  beforeEach(() => {
    sessionStorage.clear();
    clearCaches();
    reviewTimer.abandon();
    reviewTimer.reset("proposed");
  });
  afterEach(() => vi.restoreAllMocks());

  it("a box a person drew needs a second press, and any other key cancels the prompt", async () => {
    renderAt(OPEN, reviewApi([proposed({ status: "reviewed", annotations: [HUMAN_FRONT, PLATE], proposals: [] })]));
    await screen.findByTestId("box-surface");
    press("r");
    expect(screen.getByRole("status")).toHaveTextContent("Press r again to change it to rear or side");
    expect(screen.queryByTestId("rear-tag")).not.toBeInTheDocument();
    press("x");
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    press("r");
    expect(screen.getByRole("status")).toHaveTextContent("Press r again");
    press("r");
    expect(await screen.findByTestId("rear-tag")).toBeInTheDocument();
  });

  it("the first Esc cancels the prompt, the next one closes the popup", async () => {
    renderAt(OPEN, reviewApi([proposed({ status: "reviewed", annotations: [HUMAN_FRONT, PLATE], proposals: [] })]));
    await screen.findByTestId("box-surface");
    press("r");
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    expect(screen.getByTestId("where")).toHaveTextContent("open=a");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("open=a"));
  });

  it("r then r again leaves nothing unsaved, so closing does not ask", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt(OPEN, reviewApi([proposed()]));
    await screen.findByTestId("box-surface");
    press("r");
    press("r");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("open=a"));
    expect(confirm).not.toHaveBeenCalled();
  });

  it("an edit ends the just-changed state: after Remove doubtful `r` is a fresh change", async () => {
    renderAt(OPEN, reviewApi([proposed({ proposals: [FRONT, PLATE, WEAK_PLATE] })]));
    await screen.findByTestId("box-surface");
    press("r");
    expect(screen.getByRole("status")).toHaveTextContent("Changed to rear or side. Press r to undo.");
    await userEvent.click(screen.getByRole("button", { name: /Remove 1 doubtful box/ }));
    press("r");
    expect(screen.getByRole("status")).toHaveTextContent("Changed to front. Press r to undo.");
  });

  it("a converted low-confidence box is not called doubtful", async () => {
    renderAt(OPEN, reviewApi([proposed({ proposals: [{ ...FRONT, confidence: 0.2 }, PLATE] })]));
    await screen.findByTestId("box-surface");
    expect(screen.getByRole("button", { name: /Remove \d+ doubtful/ })).toBeInTheDocument();
    press("r");
    expect(screen.queryByRole("button", { name: /Remove \d+ doubtful/ })).not.toBeInTheDocument();
  });

  it("choosing a class while armed stops the armed drag", async () => {
    renderAt(OPEN, reviewApi([proposed({ proposals: [PLATE] })]));
    await screen.findByTestId("box-surface");
    press("r");
    expect(screen.getByRole("status")).toHaveTextContent("Drawing rear/side");
    press("1");
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  it("a held key does nothing after the first press", async () => {
    renderAt(OPEN, reviewApi([proposed()]));
    await screen.findByTestId("box-surface");
    fireEvent.keyDown(window, { key: "r", repeat: true });
    expect(screen.queryByTestId("rear-tag")).not.toBeInTheDocument();
  });

  it("the warning names the Cannot be read tick when that is what a rear-only save removes", async () => {
    renderAt(OPEN, reviewApi([proposed({ plate_unreadable: true, proposals: [REAR] })]));
    await screen.findByTestId("box-surface");
    expect(screen.getByRole("alert")).toHaveTextContent("the Cannot be read tick");
    expect(screen.getByRole("alert")).not.toHaveTextContent("typed plate");
  });

  it("has no warning when a rear-only save removes nothing", async () => {
    renderAt(OPEN, reviewApi([proposed({ proposals: [REAR] })]));
    await screen.findByTestId("box-surface");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("an exam image ignores r and the plate-only layout has no r button", async () => {
    renderAt(OPEN, reviewApi([proposed({ exam: true })]));
    await screen.findByTestId("box-surface");
    press("r");
    expect(screen.queryByTestId("rear-tag")).not.toBeInTheDocument();
  });
});
