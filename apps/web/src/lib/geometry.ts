// Box maths for the review editor. Everything is in fractions of the image (0..1), like the API.

export interface Rect {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

export interface ApiBox {
  cx: number;
  cy: number;
  w: number;
  h: number;
}

export type Corner = "nw" | "ne" | "sw" | "se";

export const MIN_SIZE = 0.004;
export const CORNER_TOLERANCE = 0.012;

// Six decimals is far finer than a pixel and keeps float noise out of the saved labels.
const round6 = (value: number): number => Math.round(value * 1e6) / 1e6;

const clamp01 = (value: number): number => Math.min(1, Math.max(0, value));

export function rectFromBox(box: ApiBox): Rect {
  return {
    x1: clamp01(box.cx - box.w / 2),
    y1: clamp01(box.cy - box.h / 2),
    x2: clamp01(box.cx + box.w / 2),
    y2: clamp01(box.cy + box.h / 2),
  };
}

/** Sorts the corners and clips to the image. Returns null for a box too small to be real. */
export function normalizeRect(rect: Rect): Rect | null {
  const x1 = clamp01(Math.min(rect.x1, rect.x2));
  const x2 = clamp01(Math.max(rect.x1, rect.x2));
  const y1 = clamp01(Math.min(rect.y1, rect.y2));
  const y2 = clamp01(Math.max(rect.y1, rect.y2));
  if (x2 - x1 < MIN_SIZE || y2 - y1 < MIN_SIZE) return null;
  return { x1, y1, x2, y2 };
}

export function boxFromRect(rect: Rect): ApiBox {
  const fixed = normalizeRect(rect);
  if (fixed === null) throw new Error("box is too small");
  return {
    cx: round6((fixed.x1 + fixed.x2) / 2),
    cy: round6((fixed.y1 + fixed.y2) / 2),
    w: round6(fixed.x2 - fixed.x1),
    h: round6(fixed.y2 - fixed.y1),
  };
}

export const sameRect = (a: Rect, b: Rect): boolean =>
  a.x1 === b.x1 && a.y1 === b.y1 && a.x2 === b.x2 && a.y2 === b.y2;

/** Overlap area over joined area, 0 to 1. The hub measures a rear on a front the same way. */
export function iou(a: Rect, b: Rect): number {
  const w = Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1);
  const h = Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1);
  if (w <= 0 || h <= 0) return 0;
  const inter = w * h;
  const union = (a.x2 - a.x1) * (a.y2 - a.y1) + (b.x2 - b.x1) * (b.y2 - b.y1) - inter;
  return union <= 0 ? 0 : inter / union;
}

export function contains(rect: Rect, x: number, y: number): boolean {
  return x >= rect.x1 && x <= rect.x2 && y >= rect.y1 && y <= rect.y2;
}

export function cornerAt(rect: Rect, x: number, y: number, tolerance = CORNER_TOLERANCE): Corner | null {
  const corners: [Corner, number, number][] = [
    ["nw", rect.x1, rect.y1],
    ["ne", rect.x2, rect.y1],
    ["sw", rect.x1, rect.y2],
    ["se", rect.x2, rect.y2],
  ];
  for (const [name, cx, cy] of corners) {
    if (Math.abs(x - cx) <= tolerance && Math.abs(y - cy) <= tolerance) return name;
  }
  return null;
}

/** Moves the box by (dx, dy) and keeps it inside the image without changing its size. */
export function moveRect(rect: Rect, dx: number, dy: number): Rect {
  const width = rect.x2 - rect.x1;
  const height = rect.y2 - rect.y1;
  const x1 = Math.min(1 - width, Math.max(0, rect.x1 + dx));
  const y1 = Math.min(1 - height, Math.max(0, rect.y1 + dy));
  if (x1 === rect.x1 && y1 === rect.y1) return rect; // no move: do not let float noise change x2
  return { x1, y1, x2: x1 + width, y2: y1 + height };
}

/** Drags one corner to (x, y). The opposite corner stays where it is. */
export function resizeRect(rect: Rect, corner: Corner, x: number, y: number): Rect {
  const px = clamp01(x);
  const py = clamp01(y);
  return {
    x1: corner === "nw" || corner === "sw" ? px : rect.x1,
    x2: corner === "ne" || corner === "se" ? px : rect.x2,
    y1: corner === "nw" || corner === "ne" ? py : rect.y1,
    y2: corner === "sw" || corner === "se" ? py : rect.y2,
  };
}

/** The topmost (last drawn) box under the point, or -1. Small boxes win over big ones. */
export function boxAt(rects: readonly Rect[], x: number, y: number): number {
  let best = -1;
  let bestArea = Infinity;
  rects.forEach((rect, index) => {
    if (!contains(rect, x, y)) return;
    const area = (rect.x2 - rect.x1) * (rect.y2 - rect.y1);
    if (area <= bestArea) {
      best = index;
      bestArea = area;
    }
  });
  return best;
}
