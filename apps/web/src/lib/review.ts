import type { Annotation, ImageView, NotFrontKind, ReviewBody } from "../api/types.gen";
import type { EditableBox } from "./editableBox";
import { HUB_CLASSES, MIN_FRONT_AREA, PLATE_PATTERN, REAR_VETO_IOU } from "../api/classes.gen";
import { boxFromRect, contains, iou, normalizeRect, rectFromBox } from "./geometry";

/** The boxes to start from: a person's or the auto-accepted labels if present, else the AI's. */
export function startingBoxes(image: ImageView): EditableBox[] {
  const trusted = image.status === "reviewed" || image.status === "auto_accepted";
  // a picture the backend confirmed has its own boxes; they are a starting point when nothing else was proposed
  const fromBackend: Annotation[] = [
    ...(image.backend_front ? [{ box: image.backend_front, class_id: TRUCK_FRONT, confidence: null, origin: "ai" as const }] : []),
    ...(image.backend_plate ? [{ box: image.backend_plate, class_id: PLATE, confidence: null, origin: "ai" as const }] : []),
  ];
  const source = trusted ? image.annotations : image.proposals.length > 0 ? image.proposals : fromBackend;
  return source.map((annotation) => ({
    classId: annotation.class_id,
    rect: rectFromBox(annotation.box),
    origin: trusted && image.status === "reviewed" ? "human" : annotation.origin,
    confidence: annotation.confidence ?? null,
  }));
}

export function truckFrontCount(boxes: readonly EditableBox[]): number {
  return boxes.filter((box) => box.classId === TRUCK_FRONT).length;
}

/**
 * An image is accepted with exactly one vehicle front: the one nearest the camera. That is what the
 * plate is read from, and other vehicles in the frame are not the one on the weighbridge.
 */
export function hasOneTruckFront(boxes: readonly EditableBox[]): boolean {
  return truckFrontCount(boxes) === 1;
}

/** A rear or side marked and no front: a vehicle the gate must ignore. It has no plate to type. */
export function isRearOnly(boxes: readonly EditableBox[]): boolean {
  return boxes.some((box) => box.classId === REAR_SIDE) && truckFrontCount(boxes) === 0;
}

/** True when this decision can be saved as accepted: one front and a plate answer, or a rear only. */
export function canAccept(boxes: readonly EditableBox[], plate: PlateEntry): boolean {
  if (rearOnFront(boxes)) return false;
  return isRearOnly(boxes) || (hasOneTruckFront(boxes) && plateIsDecided(plate));
}

export const REAR_ON_FRONT_MESSAGE = "A rear or side must not overlap a front. Delete the front first.";

/** A rear or side box on top of a front: the "front" is the back of a vehicle. The hub refuses it too. */
export function rearOnFront(boxes: readonly EditableBox[]): boolean {
  const fronts = boxes.filter((box) => box.classId === TRUCK_FRONT);
  return boxes.some(
    (rear) => rear.classId === REAR_SIDE && fronts.some((front) => iou(rear.rect, front.rect) >= REAR_VETO_IOU),
  );
}

const area = (box: EditableBox): number => (box.rect.x2 - box.rect.x1) * (box.rect.y2 - box.rect.y1);

/** Below this the AI is more often wrong than right, so the box is flagged. */
export const DOUBTFUL_CONFIDENCE = 0.5;

export const PLATE = HUB_CLASSES.indexOf("plate");
export const TRUCK_FRONT = HUB_CLASSES.indexOf("truck_front");
export const REAR_SIDE = HUB_CLASSES.indexOf("rear_side");

/**
 * An untouched AI box that is probably a mistake: not confident, or a plate that is not on the
 * truck's front. A box a person drew or moved is never doubtful.
 */
export function isDoubtful(box: EditableBox, all: readonly EditableBox[]): boolean {
  if (box.origin !== "ai" || box.converted) return false;
  if (box.confidence !== null && box.confidence < DOUBTFUL_CONFIDENCE) return true;
  if (box.classId === TRUCK_FRONT) {
    // a vehicle in the background: too small to read, or not the largest one in the frame
    const largest = Math.max(...all.filter((o) => o.classId === TRUCK_FRONT).map(area));
    return area(box) < MIN_FRONT_AREA || area(box) < largest;
  }
  if (box.classId !== PLATE) return false;
  const trucks = all.filter((other) => other.classId === TRUCK_FRONT);
  if (trucks.length === 0) return false;
  const cx = (box.rect.x1 + box.rect.x2) / 2;
  const cy = (box.rect.y1 + box.rect.y2) / 2;
  return !trucks.some((t) => contains(t.rect, cx, cy));
}

export interface PlateEntry {
  text: string;
  unreadable: boolean;
}

/** Upper case, without spaces or dashes: the same tidying the server does. */
export function tidyPlate(text: string): string {
  return text.replace(/[\s-]/g, "").toUpperCase();
}

export const isValidPlate = (text: string): boolean => PLATE_PATTERN.test(tidyPlate(text));

/** What the person typed counts when it is a plate, or when they ticked that it cannot be read. */
export const plateIsDecided = (entry: PlateEntry): boolean => entry.unreadable || isValidPlate(entry.text);

/** The plate box to show enlarged: the selected one if it is a plate, else the most confident. */
export function plateToShow(boxes: readonly EditableBox[], selected: number | null): EditableBox | null {
  const chosen = selected === null ? undefined : boxes[selected];
  if (chosen && chosen.classId === PLATE) return chosen;
  const plates = boxes.filter((box) => box.classId === PLATE);
  if (plates.length === 0) return null;
  return plates.reduce((best, box) => ((box.confidence ?? 1) > (best.confidence ?? 1) ? box : best));
}

export function wireBox(box: EditableBox) {
  const rect = normalizeRect(box.rect);
  return rect ? [{ class_id: box.classId, box: boxFromRect(rect) }] : [];
}

export function toReviewBody(
  boxes: readonly EditableBox[],
  unusable: boolean,
  plate: PlateEntry = { text: "", unreadable: true },
  expectedReviewedAt?: string | null, // left out: the hub does not check; null: expected never reviewed
): ReviewBody {
  const check = expectedReviewedAt === undefined ? {} : { expected_reviewed_at: expectedReviewedAt };
  if (unusable) return { annotations: [], unusable: true, ...check };
  if (isRearOnly(boxes)) return { annotations: boxes.flatMap(wireBox), ...check };
  const annotations = boxes.flatMap(wireBox);
  return plate.unreadable
    ? { annotations, plate_unreadable: true, ...check }
    : { annotations, plate_text: tidyPlate(plate.text), ...check };
}

/** The two questions and the kind, as a person left them. null: not answered. */
export interface Answers {
  front: boolean | null;
  near: boolean | null;
  kind: NotFrontKind | null;
}

export const UNANSWERED: Answers = { front: null, near: null, kind: null };

/**
 * What an image that came from a gate capture starts with. Only a decision a person made counts:
 * a saved review, or answers kept by "Send back". Blind views and exam pictures start empty.
 */
export function preAnswer(image: ImageView, blind: boolean): Answers {
  if (blind || image.exam) return UNANSWERED;
  const decided =
    image.status === "reviewed" ||
    (image.status === "proposed" &&
      (image.plate_text !== null || image.plate_unreadable || image.near_enough !== null || image.not_front_kind !== null || image.background));
  if (decided) return { front: !image.background, near: image.background ? null : image.near_enough, kind: image.not_front_kind };
  const drawn = image.annotations.some((a) => a.origin === "human" && a.class_id === HUB_CLASSES.indexOf("truck_front"));
  return drawn ? { front: true, near: null, kind: null } : UNANSWERED;
}

export const QUEUES = [
  { value: "proposed", label: "To review" },
  { value: "audit", label: "AI audit" },
  { value: "new", label: "No proposals" },
  { value: "needs_plate", label: "Plate missing" },
  { value: "reviewed", label: "Reviewed" },
  { value: "golden", label: "Golden set" },
  { value: "auto_accepted", label: "Auto-accepted" },
  { value: "unusable", label: "Rejected" },
] as const;

export type QueueName = (typeof QUEUES)[number]["value"];

export const PAGE_SIZE = 25;

/** Everything the review page keeps in its address. `open` is the image in the popup. */
export const REVIEW_DEFAULTS = { queue: "proposed", device: "", rear: "", q: "", sort: "", page: "1", open: "" };

/** By picture time; empty is the list's own order. The AI audit sample ignores it. */
export const SORTS = [
  { value: "", label: "This list's order" },
  { value: "newest", label: "Newest picture first" },
  { value: "oldest", label: "Oldest picture first" },
] as const;

export interface ReviewView {
  queue: QueueName;
  device: string;
  rear: boolean;
  q: string;
  sort: "" | "newest" | "oldest";
  page: number;
  open: string;
}

/** A pasted link with a bad value falls back to the default, so the page never shows a 422. */
export function parseReviewQuery(raw: typeof REVIEW_DEFAULTS): ReviewView {
  const queue = QUEUES.find((known) => known.value === raw.queue)?.value ?? "proposed";
  const page = Number(raw.page);
  return {
    queue,
    device: raw.device,
    rear: raw.rear === "true",
    q: raw.q.trim(),
    sort: raw.sort === "newest" || raw.sort === "oldest" ? raw.sort : "",
    page: Number.isInteger(page) && page >= 1 ? page : 1,
    open: raw.open,
  };
}

/** The filters the hub understands. `withQueue` is false for the counts, which cover every queue. */
export function toImageFilters(
  view: Pick<ReviewView, "queue" | "device" | "rear" | "q"> & Partial<Pick<ReviewView, "sort">>,
  withQueue = true,
) {
  return {
    ...(withQueue ? { status: view.queue } : {}),
    ...(withQueue && view.sort ? { sort: view.sort } : {}),
    ...(view.device ? { device: view.device } : {}),
    ...(view.rear ? { rear: "true" as const } : {}),
    ...(view.q ? { q: view.q } : {}),
  };
}

/** Exam images and the AI audit are blind: a saved plate must not show next to them. */
export const hidesPlate = (image: ImageView, queue: string): boolean =>
  image.exam || image.audit_pending || queue === "audit";

/** The plate field starts from what a person saved, never from the device. Blind images start empty. */
export function defaultPlate(image: ImageView, queue: string): PlateEntry {
  if (hidesPlate(image, queue)) return { text: "", unreadable: false };
  return { text: image.plate_text ?? "", unreadable: image.plate_unreadable };
}

/** What the device read, shown as a chip to check against the picture. Blind images show none. */
export function deviceRead(image: ImageView, queue: string): string | null {
  if (hidesPlate(image, queue)) return null;
  return image.suggested_plate ?? image.backend_digits ?? null;
}

/** Are the boxes different from the ones the image started with? */
export function boxesEdited(image: ImageView, boxes: readonly EditableBox[]): boolean {
  const plain = ({ classId, rect, origin, confidence }: EditableBox) => ({ classId, rect, origin, confidence });
  return JSON.stringify(boxes.map(plain)) !== JSON.stringify(startingBoxes(image).map(plain));
}

/**
 * Can the plate-only layout be used? Only in the plate-missing queue, with exactly one front and a
 * plate box to enlarge, and with the boxes as they were saved, so no box edit is hidden. Else the
 * full editor.
 */
export function plateOnlyFits(queue: string, image: ImageView, boxes: readonly EditableBox[]): boolean {
  return (
    queue === "needs_plate" &&
    !hidesPlate(image, queue) &&
    truckFrontCount(boxes) === 1 &&
    plateToShow(boxes, null) !== null &&
    !boxesEdited(image, boxes)
  );
}

/** Has the person changed anything on this image that is not saved yet? */
export function isDirty(
  image: ImageView,
  queue: string,
  draft: { boxes: readonly EditableBox[]; plate: PlateEntry | null; answers?: Answers } | undefined,
): boolean {
  if (draft === undefined) return false;
  if (boxesEdited(image, draft.boxes)) return true;
  if (draft.answers && image.event_id !== null) {
    const start = preAnswer(image, hidesPlate(image, queue));
    if (draft.answers.front !== start.front || draft.answers.near !== start.near || draft.answers.kind !== start.kind) return true;
  }
  if (draft.plate === null) return false;
  const start = defaultPlate(image, queue);
  return draft.plate.text !== start.text || draft.plate.unreadable !== start.unreadable;
}

const BOX_WORD: Record<string, string> = { plate: "plate", truck_front: "front", rear_side: "rear" };

const BOX_NAME: Record<string, string> = { plate: "plate", truck_front: "front", rear_side: "rear or side" };

/** What a box class is called on screen. The code names (`truck_front`) never reach a person. */
export const boxName = (classId: number): string => BOX_NAME[HUB_CLASSES[classId] ?? ""] ?? "box";

/** "1 front, 1 plate", or a dash when there are no boxes. */
export function boxSummary(image: ImageView): string {
  const counts = new Map<string, number>();
  for (const box of startingBoxes(image)) {
    const name = HUB_CLASSES[box.classId] ?? "box";
    counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  const parts = (["truck_front", "plate", "rear_side"] as const).filter((name) => counts.has(name)).map((name) => `${counts.get(name)} ${BOX_WORD[name] ?? name}`);
  return parts.length ? parts.join(", ") : "none";
}

/** Does saving a decision take the image out of this queue? Used to find the next page's start. */
export function leavesQueue(queue: string, saved: ImageView): boolean {
  switch (queue) {
    case "reviewed":
      return saved.status !== "reviewed";
    case "golden":
      return !saved.golden || saved.status !== "reviewed";
    case "unusable":
      return saved.status !== "unusable";
    default:
      return true;
  }
}
