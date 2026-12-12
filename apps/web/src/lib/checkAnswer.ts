import type { CaptureReviewBody, ImageView, NotFrontKind, ReviewBody } from "../api/types.gen";
import type { EditableBox } from "./editableBox";
import type { PlateEntry } from "./review";
import { toCaptureBody, toImageBody } from "./captureReview";
import { startingBoxes } from "./review";

/** What the person said about how near the vehicle is. */
export type Distance = "close" | "far";

export const DISTANCE_TEXT: Record<Distance, string> = {
  close: "close enough",
  far: "too far",
};

/** The plate as it was saved: typed text, or "cannot be read". */
export function savedPlate(image: Pick<ImageView, "plate_text" | "plate_unreadable">): PlateEntry {
  return image.plate_unreadable ? { text: "", unreadable: true } : { text: image.plate_text ?? "", unreadable: false };
}

/**
 * A front that was checked without saying how near it is: save the same boxes and plate again with
 * only that answer set. `near` is null to take the answer back. Nothing else is changed.
 */
export function distanceBody(image: ImageView, near: boolean | null): ReviewBody {
  return toImageBody({ front: true, near, kind: null }, startingBoxes(image), savedPlate(image), image.reviewed_at);
}

export const nearOf = (answer: Distance): boolean => answer === "close";

/** What a person said about a checked front: how near it is, or that it is not a front after all. */
export type MissingAnswer = { kind: "near"; distance: Distance } | { kind: "not_front"; why: NotFrontKind };

/** A checked front that is not a front: only a rear or side box stays, and the plate goes. */
export function notFrontBody(image: ImageView, why: NotFrontKind): ReviewBody {
  return toImageBody({ front: false, near: null, kind: why }, startingBoxes(image), savedPlate(image), image.reviewed_at);
}

/** What a person said about a gate capture nobody has checked yet. */
export type NewAnswer =
  | { kind: "front"; near: boolean; plate: PlateEntry; boxes: readonly EditableBox[] }
  | { kind: "not_front"; why: NotFrontKind };

export const NOT_FRONT_TEXT: Record<NotFrontKind, string> = { rear: "back of the vehicle", side: "side of the vehicle", no_vehicle: "no vehicle" };

/** A plate too far away to read is nothing to type: it is saved as "cannot be read". */
export const FAR_PLATE: PlateEntry = { text: "", unreadable: true };

/** The same body the full form sends for the same answers. */
export function newBody(answer: NewAnswer): CaptureReviewBody {
  return answer.kind === "front" ? toCaptureBody(true, answer.near, null, answer.boxes, answer.plate) : toCaptureBody(false, null, answer.why, [], FAR_PLATE);
}

export const missingSaid = (answer: MissingAnswer): string => (answer.kind === "near" ? DISTANCE_TEXT[answer.distance] : NOT_FRONT_TEXT[answer.why]);

export const saidAbout = (answer: NewAnswer): string =>
  answer.kind === "not_front" ? NOT_FRONT_TEXT[answer.why] : answer.near ? "front, close enough" : "front, too far";
