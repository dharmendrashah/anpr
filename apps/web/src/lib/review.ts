import type { ImageView, ReviewBody } from "../api/types.gen";
import type { EditableBox } from "../components/BoxEditor";
import { boxFromRect, normalizeRect, rectFromBox } from "./geometry";

/** The boxes to start from: a person's or the auto-accepted labels if present, else the AI's. */
export function startingBoxes(image: ImageView): EditableBox[] {
  const trusted = image.status === "reviewed" || image.status === "auto_accepted";
  const source = trusted ? image.annotations : image.proposals;
  return source.map((annotation) => ({
    classId: annotation.class_id,
    rect: rectFromBox(annotation.box),
    origin: trusted && image.status === "reviewed" ? "human" : annotation.origin,
  }));
}

export function toReviewBody(boxes: readonly EditableBox[], unusable: boolean): ReviewBody {
  if (unusable) return { annotations: [], unusable: true };
  return {
    annotations: boxes.flatMap((box) => {
      const rect = normalizeRect(box.rect);
      return rect ? [{ class_id: box.classId, box: boxFromRect(rect) }] : [];
    }),
  };
}
