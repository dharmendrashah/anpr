import { describe, expect, it } from "vitest";
import {
  boxAt,
  boxFromRect,
  cornerAt,
  iou,
  moveRect,
  normalizeRect,
  rectFromBox,
  resizeRect,
  sameRect,
  type Rect,
} from "./geometry";

const rect: Rect = { x1: 0.2, y1: 0.3, x2: 0.6, y2: 0.5 };

describe("box conversion", () => {
  it("round-trips between the API box and the corner form", () => {
    const box = { cx: 0.4, cy: 0.4, w: 0.4, h: 0.2 };
    const back = boxFromRect(rectFromBox(box));
    expect(back.cx).toBeCloseTo(box.cx);
    expect(back.w).toBeCloseTo(box.w);
    expect(back.h).toBeCloseTo(box.h);
  });

  it("clips a box that sticks out of the image", () => {
    expect(rectFromBox({ cx: 0.95, cy: 0.5, w: 0.2, h: 0.2 }).x2).toBe(1);
  });

  it("sorts corners that were drawn right to left and bottom to top", () => {
    expect(normalizeRect({ x1: 0.6, y1: 0.5, x2: 0.2, y2: 0.3 })).toEqual(rect);
  });

  it("rejects a click that is not a box", () => {
    expect(normalizeRect({ x1: 0.5, y1: 0.5, x2: 0.5, y2: 0.5 })).toBeNull();
    expect(() => boxFromRect({ x1: 0.5, y1: 0.5, x2: 0.5, y2: 0.6 })).toThrow("too small");
  });

  it("clips drawing that leaves the image", () => {
    expect(normalizeRect({ x1: -0.5, y1: 0.1, x2: 1.5, y2: 0.4 })).toEqual({
      x1: 0, y1: 0.1, x2: 1, y2: 0.4,
    });
  });
});

describe("moving", () => {
  it("keeps the size and stays inside the image", () => {
    const moved = moveRect(rect, 0.9, -0.9);
    expect(moved.x2 - moved.x1).toBeCloseTo(0.4);
    expect(moved.y2 - moved.y1).toBeCloseTo(0.2);
    expect(moved.x2).toBeCloseTo(1);
    expect(moved.y1).toBe(0);
  });
});

describe("resizing", () => {
  it("moves only the dragged corner", () => {
    expect(resizeRect(rect, "se", 0.8, 0.7)).toEqual({ x1: 0.2, y1: 0.3, x2: 0.8, y2: 0.7 });
    expect(resizeRect(rect, "nw", 0.1, 0.1)).toEqual({ x1: 0.1, y1: 0.1, x2: 0.6, y2: 0.5 });
  });

  it("can be dragged past the opposite corner and still normalises", () => {
    expect(normalizeRect(resizeRect(rect, "se", 0.1, 0.2))).toEqual({
      x1: 0.1, y1: 0.2, x2: 0.2, y2: 0.3,
    });
  });

  it("clips the dragged corner to the image", () => {
    expect(resizeRect(rect, "se", 2, 2)).toMatchObject({ x2: 1, y2: 1 });
  });
});

describe("hit testing", () => {
  it("finds a corner within the tolerance only", () => {
    expect(cornerAt(rect, 0.2, 0.3)).toBe("nw");
    expect(cornerAt(rect, 0.605, 0.505)).toBe("se");
    expect(cornerAt(rect, 0.4, 0.4)).toBeNull();
  });

  it("prefers the smaller box when boxes overlap", () => {
    const inner: Rect = { x1: 0.3, y1: 0.35, x2: 0.4, y2: 0.45 };
    expect(boxAt([rect, inner], 0.35, 0.4)).toBe(1);
    expect(boxAt([rect, inner], 0.55, 0.4)).toBe(0);
    expect(boxAt([rect, inner], 0.9, 0.9)).toBe(-1);
  });
});

describe("moving by nothing", () => {
  it("returns the same rectangle, so float noise cannot make it look edited", () => {
    const odd = { x1: 0.1, y1: 0.2, x2: 0.1 + 0.3 + 1e-12, y2: 0.7 };
    expect(moveRect(odd, 0, 0)).toBe(odd);
  });
});

describe("overlap", () => {
  const a = { x1: 0, y1: 0, x2: 0.5, y2: 0.5 };

  it("is 1 for the same box and 0 for boxes apart or only touching", () => {
    expect(iou(a, a)).toBe(1);
    expect(iou(a, { x1: 0.6, y1: 0, x2: 0.9, y2: 0.5 })).toBe(0);
    expect(iou(a, { x1: 0.5, y1: 0, x2: 0.9, y2: 0.5 })).toBe(0);
  });

  it("is overlap over joined area", () => {
    expect(iou(a, { x1: 0.25, y1: 0, x2: 0.75, y2: 0.5 })).toBeCloseTo(1 / 3);
  });

  it("tells whether two rectangles are the same", () => {
    expect(sameRect(a, { ...a })).toBe(true);
    expect(sameRect(a, { ...a, x2: 0.51 })).toBe(false);
  });
});
