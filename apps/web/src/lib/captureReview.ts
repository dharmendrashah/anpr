import type { Annotation, CaptureReviewBody, EventView } from "../api/types.gen";
import type { EditableBox } from "../components/BoxEditor";
import { HUB_CLASSES } from "../api/classes.gen";
import { boxFromRect, normalizeRect, rectFromBox } from "./geometry";
import { hasOneTruckFront, plateIsDecided, tidyPlate, type PlateEntry } from "./review";
import { plateOf } from "./captures";

/** The boxes the device drew, as editable boxes. They are the AI's until a person touches them. */
export function boxesFromDetections(detections: readonly Annotation[]): EditableBox[] {
  return detections.map((annotation) => ({
    classId: annotation.class_id,
    rect: rectFromBox(annotation.box),
    origin: "ai",
    confidence: annotation.confidence ?? null,
  }));
}

/** What to start the plate field with: what a person typed before, else what the device read. */
export function startingPlate(event: Pick<EventView, "digits" | "letters" | "review">): PlateEntry {
  if (event.review?.outcome === "unreadable") return { text: "", unreadable: true };
  return { text: event.review?.plate ?? plateOf(event) ?? "", unreadable: false };
}

export type Problem = "no-front" | "many-fronts" | "no-plate-text" | null;

/** Why this decision cannot be saved yet, or null when it can. */
export function problemWith(front: boolean, boxes: readonly EditableBox[], plate: PlateEntry): Problem {
  if (!front) return null;
  if (!hasOneTruckFront(boxes)) return boxes.some((b) => b.classId === HUB_CLASSES.indexOf("truck_front")) ? "many-fronts" : "no-front";
  return plateIsDecided(plate) ? null : "no-plate-text";
}

export const PROBLEM_TEXT: Record<Exclude<Problem, null>, string> = {
  "no-front": "Draw a box round the front of the vehicle, or choose No.",
  "many-fronts": "Keep only the vehicle nearest the camera: select the others and delete them.",
  "no-plate-text": "Type what the plate says, or tick that it cannot be read.",
};

export function toCaptureBody(front: boolean, boxes: readonly EditableBox[], plate: PlateEntry): CaptureReviewBody {
  if (!front) return { front: false };
  const annotations = boxes.flatMap((box) => {
    const rect = normalizeRect(box.rect);
    return rect ? [{ class_id: box.classId, box: boxFromRect(rect) }] : [];
  });
  return plate.unreadable ? { front: true, annotations, plate_unreadable: true } : { front: true, annotations, plate_text: tidyPlate(plate.text) };
}
