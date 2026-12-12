import { HUB_CLASSES } from "../api/classes.gen";
import type { EditableBox } from "../lib/editableBox";
import { colorOf } from "./BoxEditor";

const WORD: Record<string, string> = { truck_front: "front", plate: "plate", rear_side: "rear or side" };

interface Props {
  url: string;
  boxes: readonly EditableBox[];
  /** With `onPick`, a box can be tapped to select it. */
  selected?: number | null;
  onPick?: (index: number) => void;
}

/** The picture at full width with its boxes on it, and what each colour is. */
export function PictureWithBoxes({ url, boxes, selected = null, onPick }: Props) {
  const kinds = [...new Set(boxes.map((box) => box.classId))];
  return (
    <figure className="space-y-2">
      <div className="relative">
        <img src={url} alt="The vehicle frame" className="block w-full rounded-md bg-muted" draggable={false} />
        {boxes.map((box, i) => (
          <div
            key={i}
            data-testid="picture-box"
            role={onPick ? "button" : undefined}
            aria-label={onPick ? `Box ${i + 1}: ${WORD[HUB_CLASSES[box.classId] ?? ""] ?? "box"}` : undefined}
            aria-pressed={onPick ? i === selected : undefined}
            onClick={onPick ? () => onPick(i) : undefined}
            className={`absolute border-[3px] ${onPick ? "cursor-pointer" : ""}`}
            style={{
              left: `${box.rect.x1 * 100}%`,
              top: `${box.rect.y1 * 100}%`,
              width: `${(box.rect.x2 - box.rect.x1) * 100}%`,
              height: `${(box.rect.y2 - box.rect.y1) * 100}%`,
              borderColor: colorOf(box.classId),
              background: i === selected ? `${colorOf(box.classId)}40` : undefined,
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
