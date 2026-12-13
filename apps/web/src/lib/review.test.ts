import { describe, expect, it } from "vitest";
import type { ImageView } from "../api/types.gen";
import { withDeviceBoxes } from "./captureReview";
import { canAccept, preAnswer, isRearOnly, isValidPlate, plateIsDecided, tidyPlate, hasOneTruckFront, isDoubtful, PLATE, rearOnFront, startingBoxes, toReviewBody, TRUCK_FRONT } from "./review";

const annotation = (confidence: number | null, origin: "ai" | "human") => ({
  class_id: 0,
  box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.1 },
  confidence,
  origin,
});

const image = (over: Partial<ImageView>): ImageView => ({
  id: "i",
  uri: "gs://b/i.jpg",
  background: false,
  backend_digits: null,
  event_id: null,
  captured_at: null,
  near_enough: null,
  not_front_kind: null,
  front_area: null,
  settings_version: null,
  exam: false,
  backend_plate: null,
  backend_front: null,
  plate_box_loose: false,
  url: "https://x/i.jpg",
  width: 100,
  height: 50,
  device: "d",
  group: "g",
  status: "proposed",
  proposals: [annotation(0.8, "ai")],
  annotations: [],
  audit_pending: false,
  golden: false,
  reviewed_at: null,
  plate_text: null,
  plate_unreadable: false,
  suggested_plate: null,
  ...over,
});

describe("startingBoxes", () => {
  it("starts from the AI proposals while the image waits for a person", () => {
    const [box] = startingBoxes(image({}));
    expect(box?.origin).toBe("ai");
    expect(box?.rect.x1).toBeCloseTo(0.4);
  });

  it("starts from the accepted annotations once an image is reviewed", () => {
    const boxes = startingBoxes(
      image({ status: "reviewed", annotations: [annotation(null, "human"), annotation(null, "human")] }),
    );
    expect(boxes).toHaveLength(2);
    expect(boxes.every((b) => b.origin === "human")).toBe(true);
  });

  it("keeps the AI mark on auto-accepted labels so the auditor can tell", () => {
    const [box] = startingBoxes(image({ status: "auto_accepted", annotations: [annotation(0.9, "ai")] }));
    expect(box?.origin).toBe("ai");
  });

  it("starts from the backend's boxes when a new picture has no proposals", () => {
    const boxes = startingBoxes(
      image({
        proposals: [],
        backend_front: { cx: 0.5, cy: 0.5, w: 0.4, h: 0.6 },
        backend_plate: { cx: 0.45, cy: 0.65, w: 0.06, h: 0.09 },
      }),
    );
    expect(boxes.map((b) => b.classId).sort()).toEqual([PLATE, TRUCK_FRONT].sort());
    expect(boxes.every((b) => b.origin === "ai")).toBe(true);
  });

  it("prefers the proposals over the backend's boxes", () => {
    const boxes = startingBoxes(image({ backend_front: { cx: 0.5, cy: 0.5, w: 0.4, h: 0.6 } }));
    expect(boxes).toHaveLength(1);
  });
});

describe("toReviewBody", () => {
  it("sends the boxes the person ended with", () => {
    const body = toReviewBody(
      [{ classId: 1, rect: { x1: 0.1, y1: 0.2, x2: 0.3, y2: 0.4 }, origin: "human", confidence: null }],
      false,
    );
    expect(body.annotations).toHaveLength(1);
    expect(body.annotations[0]?.class_id).toBe(1);
    expect(body.annotations[0]?.box.w).toBeCloseTo(0.2);
    expect(body.unusable).toBeUndefined();
  });

  it("drops degenerate boxes instead of failing the whole save", () => {
    const body = toReviewBody([{ classId: 0, rect: { x1: 0.5, y1: 0.5, x2: 0.5, y2: 0.5 }, origin: "human", confidence: null }], false);
    expect(body.annotations).toEqual([]);
  });

  it("an unusable image has no boxes", () => {
    const body = toReviewBody([{ classId: 0, rect: { x1: 0.1, y1: 0.1, x2: 0.4, y2: 0.4 }, origin: "ai", confidence: 0.9 }], true);
    expect(body).toEqual({ annotations: [], unusable: true });
  });

  it("an empty reviewed image is allowed: nothing to detect is an answer", () => {
    expect(toReviewBody([], false, { text: "1871", unreadable: false })).toEqual({
      annotations: [],
      plate_text: "1871",
    });
  });
});

describe("a rear or side", () => {
  const rect = { x1: 0.1, y1: 0.1, x2: 0.6, y2: 0.7 };
  const rear = { classId: 2, rect, origin: "human" as const, confidence: null };
  const front = { classId: 1, rect, origin: "human" as const, confidence: null };
  const noPlate = { text: "", unreadable: false };

  it("with no front is a vehicle to ignore and needs no plate", () => {
    expect(isRearOnly([rear])).toBe(true);
    expect(canAccept([rear], noPlate)).toBe(true);
  });

  it("is sent without a plate answer", () => {
    expect(toReviewBody([rear], false, { text: "1871", unreadable: false })).toEqual({
      annotations: [{ class_id: 2, box: expect.objectContaining({ w: 0.5 }) }],
    });
  });

  const beside = { ...rear, rect: { x1: 0.7, y1: 0.1, x2: 0.95, y2: 0.7 } };

  it("beside a front does not make the image a rear-only one", () => {
    expect(isRearOnly([beside, front])).toBe(false);
    expect(canAccept([beside, front], noPlate)).toBe(false);
    expect(canAccept([beside, front], { text: "1871", unreadable: false })).toBe(true);
  });

  it("on top of a front cannot be accepted, as the hub refuses it", () => {
    expect(rearOnFront([rear, front])).toBe(true);
    expect(rearOnFront([beside, front])).toBe(false);
    expect(canAccept([rear, front], { text: "1871", unreadable: false })).toBe(false);
  });

  it("nothing marked still cannot be accepted", () => {
    expect(canAccept([], { text: "1871", unreadable: false })).toBe(false);
  });
});

describe("isDoubtful", () => {
  const truck = { classId: 1, rect: { x1: 0.3, y1: 0.0, x2: 0.65, y2: 0.45 }, origin: "ai" as const, confidence: 0.94 };
  const goodPlate = { classId: 0, rect: { x1: 0.5, y1: 0.33, x2: 0.58, y2: 0.38 }, origin: "ai" as const, confidence: 0.92 };
  const kerb = { classId: 0, rect: { x1: 0.72, y1: 0.35, x2: 0.78, y2: 0.4 }, origin: "ai" as const, confidence: 0.6 };
  const weak = { ...goodPlate, confidence: 0.25 };

  it("never flags a box the r key has just changed", () => {
    expect(isDoubtful({ ...weak, converted: true }, [weak])).toBe(false);
  });

  it("flags a weak AI box", () => {
    expect(isDoubtful(weak, [weak])).toBe(true);
  });

  it("flags a plate outside the truck even when the AI was fairly sure (the kerb marks)", () => {
    const all = [truck, goodPlate, kerb];
    expect(all.map((b) => isDoubtful(b, all))).toEqual([false, false, true]);
  });

  it("does not judge the plate's position when no truck was found", () => {
    expect(isDoubtful(kerb, [kerb])).toBe(false);
  });

  it("never flags a box a person drew or moved", () => {
    const mine = { ...weak, origin: "human" as const, confidence: null };
    expect(isDoubtful(mine, [mine])).toBe(false);
  });

  it("a truck box is judged by confidence only", () => {
    const unsureTruck = { ...truck, confidence: 0.3 };
    expect(isDoubtful(unsureTruck, [unsureTruck])).toBe(true);
    expect(isDoubtful(truck, [truck, kerb])).toBe(false);
  });
});

describe("hasOneTruckFront", () => {
  const box = (classId: number) => ({ classId, rect: { x1: 0.1, y1: 0.1, x2: 0.4, y2: 0.4 }, origin: "human" as const, confidence: null });
  it("needs exactly one truck_front box", () => {
    expect(hasOneTruckFront([box(1)])).toBe(true);
    expect(hasOneTruckFront([box(1), box(0)])).toBe(true);
    expect(hasOneTruckFront([box(0)])).toBe(false);
    expect(hasOneTruckFront([])).toBe(false);
    expect(hasOneTruckFront([box(1), box(1)])).toBe(false);
  });
});

describe("background vehicles", () => {
  // the weighbridge frame: a big truck near the camera and a small one far behind it
  const near = { classId: 1, rect: { x1: 0.575, y1: 0.135, x2: 0.825, y2: 0.605 }, origin: "ai" as const, confidence: 0.96 };
  const far = { classId: 1, rect: { x1: 0.26, y1: 0.33, x2: 0.32, y2: 0.47 }, origin: "ai" as const, confidence: 0.88 };
  const mid = { classId: 1, rect: { x1: 0.0, y1: 0.0, x2: 0.15, y2: 0.2 }, origin: "ai" as const, confidence: 0.9 }; // big enough, not the largest

  it("flags the far vehicle even when the AI is 88% sure of it", () => {
    expect([near, far].map((b) => isDoubtful(b, [near, far]))).toEqual([false, true]);
  });

  it("flags any truck that is not the largest", () => {
    expect([near, mid].map((b) => isDoubtful(b, [near, mid]))).toEqual([false, true]);
  });

  it("a lone small truck is flagged as too far away", () => {
    expect(isDoubtful(far, [far])).toBe(true);
  });

  it("never flags a vehicle a person drew", () => {
    expect(isDoubtful({ ...far, origin: "human", confidence: null }, [near, far])).toBe(false);
  });
});

describe("plate numbers", () => {
  it("are tidied like the server does", () => {
    expect(tidyPlate(" 283 th ")).toBe("283TH");
    expect(tidyPlate("625-ak")).toBe("625AK");
  });

  it("are digits then letters", () => {
    for (const ok of ["1871", "283TH", "33173", "8392 yr", "1234567"]) expect(isValidPlate(ok)).toBe(true);
    for (const bad of ["", "ABC", "AK625", "1871!", "12345678", "625AKXY"]) expect(isValidPlate(bad)).toBe(false);
  });

  it("count as decided when typed correctly or ticked unreadable", () => {
    expect(plateIsDecided({ text: "1871", unreadable: false })).toBe(true);
    expect(plateIsDecided({ text: "", unreadable: true })).toBe(true);
    expect(plateIsDecided({ text: "", unreadable: false })).toBe(false);
    expect(plateIsDecided({ text: "ABC", unreadable: false })).toBe(false);
  });

  it("an unreadable plate is saved without text", () => {
    expect(toReviewBody([], false, { text: "1871", unreadable: true })).toEqual({
      annotations: [],
      plate_unreadable: true,
    });
  });
});

describe("a rear or side proposed from the gate's front box", () => {
  const rear = { class_id: 2, box: { cx: 0.5, cy: 0.5, w: 0.4, h: 0.3 }, confidence: null, origin: "ai" as const };
  const front = { class_id: 1, box: { cx: 0.5, cy: 0.5, w: 0.4, h: 0.3 }, confidence: 0.9, origin: "ai" as const };
  const proposed = image({ status: "proposed", background: true, not_front_kind: "rear", proposals: [rear] });
  it("opens with the rear box, not the gate's front box", () => {
    const shown = withDeviceBoxes(proposed, { detections: [front] });
    expect(startingBoxes(shown).map((box) => box.classId)).toEqual([2]);
  });
  it("opens as not a front with the kind a person gave", () => {
    expect(preAnswer(proposed, false)).toEqual({ front: false, near: null, kind: "rear" });
  });
  it("leaves the normal capture picture starting from the gate's box", () => {
    const plain = image({ status: "proposed", proposals: [] });
    expect(withDeviceBoxes(plain, { detections: [front] }).proposals).toEqual([front]);
  });
});
