import { useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { HUB_CLASSES } from "../api/classes.gen";
import { isDoubtful } from "../lib/review";
import {
  boxAt,
  cornerAt,
  moveRect,
  normalizeRect,
  resizeRect,
  sameRect,
  type Corner,
  type Rect,
} from "../lib/geometry";

export interface EditableBox {
  classId: number;
  rect: Rect;
  origin: "ai" | "human";
  /** How sure the AI was. Null for boxes a person drew. */
  confidence: number | null;
  /** The `r` key has just changed this box between front and rear or side, and nothing else since. */
  converted?: boolean;
}

type Drag =
  | { mode: "draw"; start: { x: number; y: number }; now: { x: number; y: number } }
  | { mode: "move"; index: number; last: { x: number; y: number } }
  | { mode: "resize"; index: number; corner: Corner };

const COLORS = ["#22c55e", "#f59e0b", "#38bdf8", "#e879f9"];
const REAR_SIDE_CLASS = HUB_CLASSES.indexOf("rear_side");
export const DOUBT_COLOR = "#ef4444";
export const colorOf = (classId: number): string => COLORS[classId % COLORS.length] ?? "#22c55e";

interface Props {
  imageUrl: string;
  boxes: EditableBox[];
  selected: number | null;
  drawClass: number;
  onChange: (boxes: EditableBox[]) => void;
  onSelect: (index: number | null) => void;
  /** The picture has loaded, so the plate can first be read. */
  onLoad?: () => void;
  /** The picture would not load, for example because its signed link ran out. */
  onError?: () => void;
  /** Show the boxes only: no drawing, moving or selecting. */
  readOnly?: boolean;
}

export function BoxEditor({ imageUrl, boxes, selected, drawClass, onChange, onSelect, onLoad, onError, readOnly = false }: Props) {
  const surface = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);

  const point = (event: ReactPointerEvent): { x: number; y: number } => {
    const bounds = surface.current?.getBoundingClientRect();
    if (!bounds || bounds.width === 0 || bounds.height === 0) return { x: 0, y: 0 };
    return {
      x: (event.clientX - bounds.left) / bounds.width,
      y: (event.clientY - bounds.top) / bounds.height,
    };
  };

  const replace = (index: number, rect: Rect) =>
    onChange(boxes.map((box, i) => (i === index ? { ...box, rect, origin: "human", confidence: null } : box)));

  const onDown = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (readOnly) return;
    const p = point(event);
    event.currentTarget.setPointerCapture?.(event.pointerId);
    const picked = selected === null ? null : boxes[selected];
    if (selected !== null && picked) {
      const corner = cornerAt(picked.rect, p.x, p.y);
      if (corner) {
        setDrag({ mode: "resize", index: selected, corner });
        return;
      }
    }
    const hit = boxAt(
      boxes.map((box) => box.rect),
      p.x,
      p.y,
    );
    if (hit >= 0) {
      onSelect(hit);
      setDrag({ mode: "move", index: hit, last: p });
      return;
    }
    onSelect(null);
    setDrag({ mode: "draw", start: p, now: p });
  };

  const onMove = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (!drag) return;
    const p = point(event);
    if (drag.mode === "draw") {
      setDrag({ ...drag, now: p });
    } else if (drag.mode === "move") {
      const box = boxes[drag.index];
      const moved = box ? moveRect(box.rect, p.x - drag.last.x, p.y - drag.last.y) : null;
      if (box && moved && !sameRect(moved, box.rect)) replace(drag.index, moved);
      setDrag({ ...drag, last: p });
    } else {
      const box = boxes[drag.index];
      const resized = box ? resizeRect(box.rect, drag.corner, p.x, p.y) : null;
      if (box && resized && !sameRect(resized, box.rect)) replace(drag.index, resized);
    }
  };

  const onUp = () => {
    if (drag?.mode === "draw") {
      const rect = normalizeRect({ x1: drag.start.x, y1: drag.start.y, x2: drag.now.x, y2: drag.now.y });
      if (rect) {
        onChange([...boxes, { classId: drawClass, rect, origin: "human", confidence: null }]);
        onSelect(boxes.length);
      }
    } else if (drag) {
      // a resize may have flipped the corners; settle them once the drag ends
      const box = boxes[drag.index];
      const fixed = box ? normalizeRect(box.rect) : null;
      // a bare click changes nothing, so it must not turn an AI box into a human one
      if (box && fixed && !sameRect(fixed, box.rect)) replace(drag.index, fixed);
    }
    setDrag(null);
  };

  const drawing =
    drag?.mode === "draw"
      ? { x1: drag.start.x, y1: drag.start.y, x2: drag.now.x, y2: drag.now.y }
      : null;

  return (
    <div className="relative select-none bg-black">
      <img src={imageUrl} alt="vehicle frame" className="block w-full" draggable={false} onLoad={onLoad} onError={onError} />
      <svg
        ref={surface}
        data-testid="box-surface"
        className={`absolute inset-0 h-full w-full touch-none ${readOnly ? "" : "cursor-crosshair"}`}
        viewBox="0 0 1 1"
        preserveAspectRatio="none"
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={() => setDrag(null)}
      >
        {boxes.map((box, index) => (
          <g key={index} data-testid="box">
            <rect
              x={box.rect.x1}
              y={box.rect.y1}
              width={box.rect.x2 - box.rect.x1}
              height={box.rect.y2 - box.rect.y1}
              fill={index === selected ? `${colorOf(box.classId)}33` : "none"}
              stroke={isDoubtful(box, boxes) ? DOUBT_COLOR : colorOf(box.classId)}
              strokeWidth={index === selected ? 3 : 2}
              strokeDasharray={box.origin === "ai" ? "6 4" : undefined}
              vectorEffect="non-scaling-stroke"
            />
          </g>
        ))}
        {drawing && (
          <rect
            x={Math.min(drawing.x1, drawing.x2)}
            y={Math.min(drawing.y1, drawing.y2)}
            width={Math.abs(drawing.x2 - drawing.x1)}
            height={Math.abs(drawing.y2 - drawing.y1)}
            fill="none"
            stroke="#fff"
            strokeWidth={2}
            vectorEffect="non-scaling-stroke"
          />
        )}
      </svg>
      {boxes.map((box, index) =>
        box.origin === "ai" && box.confidence !== null ? (
          <span
            key={index}
            data-testid="box-label"
            className="pointer-events-none absolute -translate-y-full whitespace-nowrap rounded-sm px-1 text-[11px] font-medium leading-4 text-white"
            style={{
              left: `${box.rect.x1 * 100}%`,
              top: `${box.rect.y1 * 100}%`,
              background: isDoubtful(box, boxes) ? DOUBT_COLOR : colorOf(box.classId),
            }}
          >
            {HUB_CLASSES[box.classId] ?? "box"} {Math.round(box.confidence * 100)}%
          </span>
        ) : null,
      )}
      {boxes.map((box, index) =>
        box.classId === REAR_SIDE_CLASS ? (
          <span
            key={index}
            data-testid="rear-tag"
            className="pointer-events-none absolute whitespace-nowrap rounded-sm bg-black/70 px-1 text-[11px] font-medium leading-4 text-white"
            style={{ left: `${box.rect.x1 * 100}%`, top: `${box.rect.y2 * 100}%` }}
          >
            Rear or side
          </span>
        ) : null,
      )}
      <ul className="pointer-events-none absolute left-2 top-2 space-y-1 text-xs">
        {HUB_CLASSES.map((name, id) => (
          <li key={name} className="rounded bg-black/60 px-2 py-0.5 text-white">
            <span style={{ color: colorOf(id) }}>■</span> {name}
          </li>
        ))}
      </ul>
    </div>
  );
}
