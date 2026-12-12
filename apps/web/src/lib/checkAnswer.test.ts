import { describe, expect, it } from "vitest";
import { reviewImage } from "../reviewFixtures";
import { distanceBody, missingSaid, nearOf, notFrontBody, savedPlate } from "./checkAnswer";

const saved = (over = {}) =>
  reviewImage("img-1", {
    status: "reviewed",
    reviewed_at: "2026-12-10T08:00:00Z",
    annotations: [
      { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.6, h: 0.7 }, confidence: null, origin: "human" },
      { class_id: 0, box: { cx: 0.5, cy: 0.6, w: 0.2, h: 0.1 }, confidence: null, origin: "human" },
    ],
    plate_text: "1871",
    ...over,
  });

describe("the close-or-far answer for a checked front", () => {
  it("keeps the saved boxes and plate and sets only the distance", () => {
    const body = distanceBody(saved(), true);
    expect(body.near_enough).toBe(true);
    expect(body.plate_text).toBe("1871");
    expect(body.plate_unreadable).toBeUndefined();
    expect(body.annotations.map((box) => box.class_id)).toEqual([1, 0]);
    expect(body.annotations[0]?.box.cx).toBeCloseTo(0.5);
    expect(body.expected_reviewed_at).toBe("2026-12-10T08:00:00Z");
  });

  it("keeps a plate that cannot be read as it is", () => {
    const body = distanceBody(saved({ plate_text: null, plate_unreadable: true }), false);
    expect(body.near_enough).toBe(false);
    expect(body.plate_unreadable).toBe(true);
    expect(body.plate_text).toBeUndefined();
  });

  it("takes the answer back with null", () => {
    expect(distanceBody(saved(), null).near_enough).toBeNull();
  });

  it("is never a not-a-front save", () => {
    expect(distanceBody(saved(), true).not_front_kind).toBeUndefined();
  });

  it("reads the saved plate, or an empty one", () => {
    expect(savedPlate(saved())).toEqual({ text: "1871", unreadable: false });
    expect(savedPlate(saved({ plate_text: null }))).toEqual({ text: "", unreadable: false });
    expect(savedPlate(saved({ plate_unreadable: true }))).toEqual({ text: "", unreadable: true });
  });

  it("maps the answer to the boolean the hub takes", () => {
    expect(nearOf("close")).toBe(true);
    expect(nearOf("far")).toBe(false);
  });

  it("saves not a front with only a rear or side box and no plate", () => {
    const withRear = saved({ annotations: [...saved().annotations, { class_id: 2, box: { cx: 0.2, cy: 0.4, w: 0.2, h: 0.2 }, confidence: null, origin: "human" }] });
    const body = notFrontBody(withRear, "side");
    expect(body.not_front_kind).toBe("side");
    expect(body.annotations.map((box) => box.class_id)).toEqual([2]);
    expect(body).not.toHaveProperty("plate_text");
    expect(body).not.toHaveProperty("near_enough");
    expect(body.expected_reviewed_at).toBe("2026-12-10T08:00:00Z");
  });

  it("says each answer in words", () => {
    expect(missingSaid({ kind: "near", distance: "far" })).toBe("too far");
    expect(missingSaid({ kind: "not_front", why: "rear" })).toBe("back of the vehicle");
  });
});
