import { describe, expect, it } from "vitest";
import { reviewImage } from "../reviewFixtures";
import { REVIEW_DEFAULTS, boxSummary, defaultPlate, hidesPlate, isDirty, leavesQueue, parseReviewQuery, startingBoxes, toImageFilters } from "./review";

describe("the review address", () => {
  it("reads good values and falls back on bad ones", () => {
    const view = parseReviewQuery({ ...REVIEW_DEFAULTS, queue: "reviewed", page: "3", rear: "true", q: " 18 ", device: "wb1", open: "x" });
    expect(view).toEqual({ queue: "reviewed", device: "wb1", rear: true, q: "18", page: 3, open: "x" });
    const bad = parseReviewQuery({ ...REVIEW_DEFAULTS, queue: "nonsense", page: "0", rear: "false" });
    expect(bad).toMatchObject({ queue: "proposed", page: 1, rear: false });
    expect(parseReviewQuery({ ...REVIEW_DEFAULTS, page: "2.5" }).page).toBe(1);
  });

  it("sends only the filters that are set, and leaves the queue out of the counts", () => {
    const view = parseReviewQuery({ ...REVIEW_DEFAULTS, device: "wb1", rear: "true" });
    expect(toImageFilters(view)).toEqual({ status: "proposed", device: "wb1", rear: "true" });
    expect(toImageFilters(view, false)).toEqual({ device: "wb1", rear: "true" });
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

  it("starts the plate from the saved one, else the device's read", () => {
    expect(defaultPlate(reviewImage("a", { plate_text: "8392YR" })).text).toBe("8392YR");
    expect(defaultPlate(reviewImage("a")).text).toBe("1871");
  });

  it("is dirty only when the boxes or the plate differ from the start", () => {
    const image = reviewImage("a");
    const boxes = startingBoxes(image);
    expect(isDirty(image, undefined)).toBe(false);
    expect(isDirty(image, { boxes, plate: null })).toBe(false);
    expect(isDirty(image, { boxes, plate: defaultPlate(image) })).toBe(false);
    expect(isDirty(image, { boxes, plate: { text: "55", unreadable: false } })).toBe(true);
    expect(isDirty(image, { boxes: boxes.slice(1), plate: null })).toBe(true);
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
