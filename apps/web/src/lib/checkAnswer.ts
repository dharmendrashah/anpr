import type { ImageView, ReviewBody } from "../api/types.gen";
import type { PlateEntry } from "./review";
import { toImageBody } from "./captureReview";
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
