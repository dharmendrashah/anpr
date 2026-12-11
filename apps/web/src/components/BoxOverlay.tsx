import type { ImageView } from "../api/types.gen";
import { startingBoxes } from "../lib/review";
import { colorOf } from "./BoxEditor";

/**
 * A small picture with its boxes drawn on it, read only. The wrapper is exactly the picture, so
 * the boxes (in percent) land on the right place (L41).
 */
export function BoxOverlay({ image, className = "w-28" }: { image: ImageView; className?: string }) {
  return (
    <div className={`relative self-start ${className}`} data-testid="thumbnail">
      <img src={image.url} alt="" loading="lazy" className="block w-full rounded-sm bg-muted" draggable={false} />
      {startingBoxes(image).map((box, i) => (
        <div
          key={i}
          data-testid="thumb-box"
          className="absolute border"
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
  );
}
