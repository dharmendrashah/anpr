import { describe, expect, it } from "vitest";
import type { Annotation } from "../api/types.gen";
import type { EditableBox } from "../components/BoxEditor";
import { boxesFromDetections, checklist, problemWith, startingPlate, toCaptureBody } from "./captureReview";

const truck: Annotation = { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.4, h: 0.4 }, confidence: 0.9, origin: "ai" };
const plate: Annotation = { class_id: 0, box: { cx: 0.5, cy: 0.6, w: 0.1, h: 0.05 }, confidence: 0.5, origin: "ai" };
const typed = (text: string) => ({ text, unreadable: false });

describe("boxes from the device", () => {
  it("become the AI's editable boxes with their confidence", () => {
    const [first] = boxesFromDetections([truck]);
    expect(first).toMatchObject({ classId: 1, origin: "ai", confidence: 0.9 });
    expect(first?.rect.x1).toBeCloseTo(0.3);
    expect(first?.rect.y2).toBeCloseTo(0.6);
  });
});

describe("what the plate field starts with", () => {
  const event = (over: object) => ({ digits: "56880", letters: null, review: null, ...over }) as Parameters<typeof startingPlate>[0];
  it("is the device's read", () => {
    expect(startingPlate(event({}))).toEqual({ text: "56880", unreadable: false });
    expect(startingPlate(event({ letters: "WA" }))).toEqual({ text: "56880WA", unreadable: false });
  });
  it("is empty when the device read nothing", () => {
    expect(startingPlate(event({ digits: null }))).toEqual({ text: "", unreadable: false });
  });
  it("is what a person typed before, over the device's read", () => {
    expect(startingPlate(event({ review: { outcome: "corrected", checked_at: "t", plate: "56300", image_id: null } }))).toEqual({ text: "56300", unreadable: false });
  });
  it("remembers that a person said it cannot be read", () => {
    expect(startingPlate(event({ review: { outcome: "unreadable", checked_at: "t", plate: null, image_id: null } }))).toEqual({ text: "", unreadable: true });
  });
});

describe("whether a decision can be saved", () => {
  const boxes = boxesFromDetections([truck, plate]);
  it("needs one vehicle front and a plate decision", () => {
    expect(problemWith(true, true, null, boxes, typed("56300"))).toBeNull();
    expect(problemWith(true, true, null, boxes, typed(""))).toBe("no-plate-text");
    expect(problemWith(true, true, null, boxes, { text: "", unreadable: true })).toBeNull();
    expect(problemWith(true, true, null, boxes, typed("ABC"))).toBe("no-plate-text");
  });
  it("says which way the front is wrong", () => {
    expect(problemWith(true, true, null, boxesFromDetections([plate]), typed("1"))).toBe("no-front");
    expect(problemWith(true, true, null, boxesFromDetections([truck, truck]), typed("1"))).toBe("many-fronts");
  });
  it("asks nothing of a capture that is not a front", () => {
    expect(problemWith(false, null, "rear", [], typed(""))).toBeNull();
  });
});

describe("the request", () => {
  const boxes: EditableBox[] = boxesFromDetections([truck, plate]);
  it("carries the boxes and the tidied plate", () => {
    const body = toCaptureBody(true, true, null, boxes, typed(" 56-300 wa "));
    expect(body.front).toBe(true);
    expect(body.plate_text).toBe("56300WA");
    expect(body.annotations).toHaveLength(2);
    expect(body.annotations?.[0]).toMatchObject({ class_id: 1 });
    expect(body.annotations?.[0]?.box.cx).toBeCloseTo(0.5);
  });
  it("says the plate cannot be read, without text", () => {
    expect(toCaptureBody(true, true, null, boxes, { text: "123", unreadable: true })).toMatchObject({ plate_unreadable: true });
    expect(toCaptureBody(true, true, null, boxes, { text: "123", unreadable: true })).not.toHaveProperty("plate_text");
  });
  it("is just a no for a rear or a side", () => {
    expect(toCaptureBody(false, null, null, boxes, typed("56300"))).toEqual({ front: false });
  });
  it("leaves out a box too small to be real", () => {
    const tiny: EditableBox = { classId: 0, origin: "human", confidence: null, rect: { x1: 0.5, y1: 0.5, x2: 0.5005, y2: 0.5005 } };
    expect(toCaptureBody(true, true, null, [...boxes, tiny], typed("1")).annotations).toHaveLength(2);
  });
});

describe("the checklist of a capture", () => {
  const found = { status: "verified", queried: "1", match_type: "ALL_DIGITS", matched_value: "1" } as never;
  const boxes = boxesFromDetections([truck, plate]);

  it("needs the front question answered first, then how near it was", () => {
    expect(problemWith(null, null, null, boxes, typed("1871"))).toBe("front-unanswered");
    expect(problemWith(true, null, null, boxes, typed("1871"))).toBe("near-unanswered");
    expect(problemWith(false, null, "rear", boxes, typed(""))).toBeNull();
  });

  it("sends how near it was with a front, and nothing with a rear", () => {
    expect(toCaptureBody(true, false, null, boxes, typed("1871"))).toMatchObject({ near_enough: false });
    expect(toCaptureBody(false, null, null, boxes, typed("1871"))).toEqual({ front: false });
  });

  it("lists all five questions for a front, with the backend answer as it is", () => {
    const rows = checklist(true, true, null, boxes, typed("1871WA"), found);
    expect(rows.map((r) => r.question)).toEqual([
      "Front of the vehicle",
      "Close enough to the gate",
      "Plate there",
      "Plate readable, digits with letters",
      "Backend confirms this trip",
    ]);
    expect(rows.map((r) => r.tone)).toEqual(["yes", "yes", "yes", "yes", "yes"]);
  });

  it("shows a rear as only the front answer and the backend", () => {
    expect(checklist(false, null, null, boxes, typed(""), null).map((r) => r.tone)).toEqual(["no", "open"]);
  });

  it("tells digits only, unreadable and no plate box apart", () => {
    expect(checklist(true, false, null, boxes, typed("1871"), null)[3]).toMatchObject({ answer: "Digits only" });
    expect(checklist(true, false, null, boxes, { text: "", unreadable: true }, null)[3]).toMatchObject({ tone: "no" });
    expect(checklist(true, false, null, boxesFromDetections([truck]), typed("1871"), null)[2]).toMatchObject({ tone: "no" });
    expect(checklist(true, false, null, boxes, typed("1871"), null)[1]).toMatchObject({ answer: "No, too far", tone: "no" });
  });
});

describe("what a not-front shows", () => {
  const boxes = boxesFromDetections([truck, plate]);

  it("must be said before a not-front can be saved", () => {
    expect(problemWith(false, null, null, boxes, typed(""))).toBe("kind-unanswered");
    expect(problemWith(false, null, "side", boxes, typed(""))).toBeNull();
  });

  it("is sent with the not-front and nothing else", () => {
    expect(toCaptureBody(false, null, "rear", boxes, typed("1871"))).toEqual({ front: false, not_front_kind: "rear" });
  });

  it("shows in the checklist in words", () => {
    expect(checklist(false, null, "rear", boxes, typed(""), null)[0]).toMatchObject({ answer: "No, the rear of the vehicle", tone: "no" });
    expect(checklist(false, null, "no_vehicle", boxes, typed(""), null)[0]).toMatchObject({ answer: "No, no vehicle" });
  });
});
