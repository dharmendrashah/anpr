import { describe, expect, it } from "vitest";
import { reviewImage } from "../reviewFixtures";
import { REVIEW_DEFAULTS, boxSummary, defaultPlate, deviceRead, hidesPlate, isDirty, plateOnlyFits, leavesQueue, parseReviewQuery, startingBoxes, toImageFilters } from "./review";

describe("the review address", () => {
  it("reads good values and falls back on bad ones", () => {
    const view = parseReviewQuery({ ...REVIEW_DEFAULTS, queue: "reviewed", page: "3", rear: "true", q: " 18 ", device: "wb1", open: "x" });
    expect(view).toEqual({ queue: "reviewed", device: "wb1", rear: true, q: "18", sort: "", page: 3, open: "x" });
    const bad = parseReviewQuery({ ...REVIEW_DEFAULTS, queue: "nonsense", page: "0", rear: "false" });
    expect(bad).toMatchObject({ queue: "proposed", page: 1, rear: false });
    expect(parseReviewQuery({ ...REVIEW_DEFAULTS, page: "2.5" }).page).toBe(1);
  });

  it("sends only the filters that are set, and leaves the queue out of the counts", () => {
    const view = parseReviewQuery({ ...REVIEW_DEFAULTS, device: "wb1", rear: "true" });
    expect(toImageFilters(view)).toEqual({ status: "proposed", device: "wb1", rear: "true" });
    expect(toImageFilters(view, false)).toEqual({ device: "wb1", rear: "true" });
  });

  it("sends a sort only when one is chosen, drops an unknown one, and keeps it out of the counts", () => {
    const view = parseReviewQuery({ ...REVIEW_DEFAULTS, sort: "oldest" });
    expect(toImageFilters(view)).toEqual({ status: "proposed", sort: "oldest" });
    expect(toImageFilters(view, false)).toEqual({});
    expect(parseReviewQuery({ ...REVIEW_DEFAULTS, sort: "random" }).sort).toBe("");
  });
});

describe("what a row and the popup know", () => {
  it("summarises the boxes, front first", () => {
    expect(boxSummary(reviewImage("a"))).toBe("1 front, 1 plate");
    expect(boxSummary(reviewImage("a", { proposals: [] }))).toBe("none");
  });

  it("hides the plate of an exam image, an audit image and the audit queue", () => {
    expect(hidesPlate(reviewImage("a", { exam: true }), "reviewed")).toBe(true);
    expect(hidesPlate(reviewImage("a", { audit_pending: true }), "reviewed")).toBe(true);
    expect(hidesPlate(reviewImage("a"), "audit")).toBe(true);
    expect(hidesPlate(reviewImage("a"), "reviewed")).toBe(false);
  });

  it("starts the plate from the saved one only, never from the device", () => {
    expect(defaultPlate(reviewImage("a", { plate_text: "8392YR" }), "reviewed").text).toBe("8392YR");
    expect(defaultPlate(reviewImage("a", { plate_text: null, suggested_plate: "1871" }), "reviewed").text).toBe("");
  });

  it("is blind in the audit queue even after a save cleared audit_pending", () => {
    const saved = reviewImage("a", { plate_text: "8392YR", suggested_plate: "1871", audit_pending: false });
    expect(defaultPlate(saved, "audit")).toEqual({ text: "", unreadable: false });
    expect(deviceRead(saved, "audit")).toBeNull();
    expect(deviceRead(saved, "reviewed")).toBe("1871");
    expect(deviceRead(reviewImage("a", { exam: true }), "reviewed")).toBeNull();
  });

  it("reads the device's digits when there is no suggestion", () => {
    expect(deviceRead(reviewImage("a", { suggested_plate: null, backend_digits: "4471" }), "needs_plate")).toBe("4471");
    expect(deviceRead(reviewImage("a", { suggested_plate: null }), "needs_plate")).toBeNull();
  });

  it("uses the plate-only layout for one front and a plate, in plate-missing only, with boxes unedited", () => {
    const image = reviewImage("a", { status: "auto_accepted", annotations: reviewImage("a").proposals });
    const boxes = startingBoxes(image);
    expect(plateOnlyFits("needs_plate", image, boxes)).toBe(true);
    expect(plateOnlyFits("proposed", image, boxes)).toBe(false);
    expect(plateOnlyFits("needs_plate", image, boxes.slice(0, 1))).toBe(false);
    expect(plateOnlyFits("needs_plate", image, [...boxes, ...boxes.slice(0, 1)])).toBe(false);
    expect(plateOnlyFits("needs_plate", image, boxes.slice(1))).toBe(false);
    expect(plateOnlyFits("needs_plate", reviewImage("a", { exam: true }), boxes)).toBe(false);
    const nudged = boxes.map((box, i) => (i === 0 ? { ...box, rect: { ...box.rect, x1: 0.01 } } : box));
    expect(plateOnlyFits("needs_plate", image, nudged)).toBe(false);
  });

  it("is dirty only when the boxes or the plate differ from the start", () => {
    const image = reviewImage("a");
    const boxes = startingBoxes(image);
    expect(isDirty(image, "proposed", undefined)).toBe(false);
    expect(isDirty(image, "proposed", { boxes, plate: null })).toBe(false);
    expect(isDirty(image, "proposed", { boxes, plate: defaultPlate(image, "proposed") })).toBe(false);
    expect(isDirty(image, "proposed", { boxes, plate: { text: "55", unreadable: false } })).toBe(true);
    expect(isDirty(image, "proposed", { boxes: boxes.slice(1), plate: null })).toBe(true);
  });

  it("knows which saves take an image out of the queue", () => {
    const reviewed = reviewImage("a", { status: "reviewed" });
    expect(leavesQueue("proposed", reviewed)).toBe(true);
    expect(leavesQueue("reviewed", reviewed)).toBe(false);
    expect(leavesQueue("unusable", reviewed)).toBe(true);
    expect(leavesQueue("unusable", reviewImage("a", { status: "unusable" }))).toBe(false);
    expect(leavesQueue("reviewed", reviewImage("a", { status: "unusable" }))).toBe(true);
    expect(leavesQueue("golden", reviewImage("a", { status: "reviewed", golden: true }))).toBe(false);
    expect(leavesQueue("golden", reviewImage("a", { status: "reviewed", golden: false }))).toBe(true);
  });
});
