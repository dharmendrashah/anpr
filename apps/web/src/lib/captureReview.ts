import type { Annotation, CaptureReviewBody, EventView, NotFrontKind, Verification } from "../api/types.gen";
import type { EditableBox } from "../components/BoxEditor";
import { HUB_CLASSES } from "../api/classes.gen";
import { boxFromRect, normalizeRect, rectFromBox } from "./geometry";
import { hasOneTruckFront, plateIsDecided, tidyPlate, type PlateEntry } from "./review";
import { backendShort, plateOf } from "./captures";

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

export type Problem = "front-unanswered" | "kind-unanswered" | "near-unanswered" | "no-front" | "many-fronts" | "no-plate-text" | null;

/** Why this decision cannot be saved yet, or null when it can. */
export function problemWith(front: boolean | null, near: boolean | null, kind: NotFrontKind | null, boxes: readonly EditableBox[], plate: PlateEntry): Problem {
  if (front === null) return "front-unanswered";
  if (!front) return kind === null ? "kind-unanswered" : null;
  if (near === null) return "near-unanswered";
  if (!hasOneTruckFront(boxes)) return boxes.some((b) => b.classId === HUB_CLASSES.indexOf("truck_front")) ? "many-fronts" : "no-front";
  return plateIsDecided(plate) ? null : "no-plate-text";
}

export const PROBLEM_TEXT: Record<Exclude<Problem, null>, string> = {
  "front-unanswered": "Say whether this is the front of the vehicle nearest the camera.",
  "kind-unanswered": "Say what it is: the rear of the vehicle, a side, or no vehicle.",
  "near-unanswered": "Say whether the vehicle is close enough to the gate to read the plate.",
  "no-front": "Draw a box round the front of the vehicle, or choose No.",
  "many-fronts": "Keep only the vehicle nearest the camera: select the others and delete them.",
  "no-plate-text": "Type what the plate says, or tick that it cannot be read.",
};

export function toCaptureBody(front: boolean, near: boolean | null, kind: NotFrontKind | null, boxes: readonly EditableBox[], plate: PlateEntry): CaptureReviewBody {
  if (!front) return kind === null ? { front: false } : { front: false, not_front_kind: kind };
  const annotations = boxes.flatMap((box) => {
    const rect = normalizeRect(box.rect);
    return rect ? [{ class_id: box.classId, box: boxFromRect(rect) }] : [];
  });
  return plate.unreadable
    ? { front: true, annotations, near_enough: near, plate_unreadable: true }
    : { front: true, annotations, near_enough: near, plate_text: tidyPlate(plate.text) };
}

export const KIND_TEXT: Record<NotFrontKind, string> = {
  rear: "No, the rear of the vehicle",
  side: "No, the side of the vehicle",
  no_vehicle: "No, no vehicle",
};

export const BULK_KIND_TEXT: Record<NotFrontKind, string> = {
  rear: "Rear of vehicle",
  side: "Side of vehicle",
  no_vehicle: "No vehicle",
};

export const BACKEND_QUESTION = "Backend confirms this trip";

export interface CheckRow {
  question: string;
  answer: string;
  tone: "yes" | "no" | "open";
}

const yesNo = (value: boolean | null, yes: string, no: string): Pick<CheckRow, "answer" | "tone"> =>
  value === null ? { answer: "Not answered", tone: "open" } : value ? { answer: yes, tone: "yes" } : { answer: no, tone: "no" };

/** The five things a check settles, as they stand now. Two are answered by the person, three come from the picture and the backend. */
export function checklist(
  front: boolean | null,
  near: boolean | null,
  kind: NotFrontKind | null,
  boxes: readonly EditableBox[],
  plate: PlateEntry,
  verification: Verification | null,
): CheckRow[] {
  const backend: CheckRow = {
    question: BACKEND_QUESTION,
    answer: backendShort(verification),
    tone: verification?.status === "verified" ? "yes" : verification === null || verification.status === "skipped" ? "open" : "no",
  };
  const first: CheckRow = { question: "Front of the vehicle", ...yesNo(front, "Yes", kind === null ? "No, a rear or a side" : KIND_TEXT[kind]) };
  if (front === false) return [first, backend];
  const hasPlate = boxes.some((b) => b.classId === HUB_CLASSES.indexOf("plate"));
  const letters = /[A-Z]/.test(plate.text);
  const reading: Pick<CheckRow, "answer" | "tone"> = plate.unreadable
    ? { answer: "No, cannot read it", tone: "no" }
    : plate.text === ""
      ? { answer: "Not typed yet", tone: "open" }
      : letters
        ? { answer: "Yes, digits and letters", tone: "yes" }
        : { answer: "Digits only", tone: "open" };
  return [
    first,
    { question: "Close enough to the gate", ...yesNo(near, "Yes", "No, too far") },
    { question: "Plate there", ...yesNo(hasPlate, "Yes", "No plate box") },
    { question: "Plate readable, digits with letters", ...reading },
    backend,
  ];
}
