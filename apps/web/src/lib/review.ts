import type { ImageView, ReviewBody } from "../api/types.gen";
import type { EditableBox } from "../components/BoxEditor";
import { HUB_CLASSES, MIN_FRONT_AREA, PLATE_PATTERN } from "../api/classes.gen";
import { boxFromRect, contains, normalizeRect, rectFromBox } from "./geometry";

/** The boxes to start from: a person's or the auto-accepted labels if present, else the AI's. */
export function startingBoxes(image: ImageView): EditableBox[] {
  const trusted = image.status === "reviewed" || image.status === "auto_accepted";
  const source = trusted ? image.annotations : image.proposals;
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
  return isRearOnly(boxes) || (hasOneTruckFront(boxes) && plateIsDecided(plate));
}

const area = (box: EditableBox): number => (box.rect.x2 - box.rect.x1) * (box.rect.y2 - box.rect.y1);

/** Below this the AI is more often wrong than right, so the box is flagged. */
export const DOUBTFUL_CONFIDENCE = 0.5;

const PLATE = HUB_CLASSES.indexOf("plate");
const TRUCK_FRONT = HUB_CLASSES.indexOf("truck_front");
const REAR_SIDE = HUB_CLASSES.indexOf("rear_side");

/**
 * An untouched AI box that is probably a mistake: not confident, or a plate that is not on the
 * truck's front. A box a person drew or moved is never doubtful.
 */
export function isDoubtful(box: EditableBox, all: readonly EditableBox[]): boolean {
  if (box.origin !== "ai") return false;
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

function wireBox(box: EditableBox) {
  const rect = normalizeRect(box.rect);
  return rect ? [{ class_id: box.classId, box: boxFromRect(rect) }] : [];
}

export function toReviewBody(
  boxes: readonly EditableBox[],
  unusable: boolean,
  plate: PlateEntry = { text: "", unreadable: true },
): ReviewBody {
  if (unusable) return { annotations: [], unusable: true };
  if (isRearOnly(boxes)) return { annotations: boxes.flatMap(wireBox) };
  const annotations = boxes.flatMap(wireBox);
  return plate.unreadable
    ? { annotations, plate_unreadable: true }
    : { annotations, plate_text: tidyPlate(plate.text) };
}
