import type { ImageView } from "../api/types.gen";
import { HUB_CLASSES } from "../api/classes.gen";
import { startingBoxes } from "../lib/review";
import { colorOf } from "./BoxEditor";

const WORD: Record<string, string> = { truck_front: "front", plate: "plate", rear_side: "rear or side" };

/** The picture at full width with the saved boxes on it, and what each colour is. Read only. */
export function PictureWithBoxes({ image }: { image: ImageView }) {
  const boxes = startingBoxes(image);
  const kinds = [...new Set(boxes.map((box) => box.classId))];
  return (
    <figure className="space-y-2">
      <div className="relative">
        <img src={image.url} alt="The vehicle frame" className="block w-full rounded-md bg-muted" draggable={false} />
        {boxes.map((box, i) => (
          <div
            key={i}
            data-testid="picture-box"
            className="absolute border-[3px]"
            style={{
              left: `${box.rect.x1 * 100}%`,
              top: `${box.rect.y1 * 100}%`,
              width: `${(box.rect.x2 - box.rect.x1) * 100}%`,
              height: `${(box.rect.y2 - box.rect.y1) * 100}%`,
              borderColor: colorOf(box.classId),
            }}
          />
        ))}
      </div>
      {kinds.length > 0 && (
        <figcaption className="flex flex-wrap gap-3 text-xs text-muted-foreground">
          {kinds.map((id) => (
            <span key={id}>
              <span style={{ color: colorOf(id) }}>■</span> {WORD[HUB_CLASSES[id] ?? ""] ?? "box"}
            </span>
          ))}
        </figcaption>
      )}
    </figure>
  );
}
