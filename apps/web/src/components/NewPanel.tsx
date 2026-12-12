import { useRef, useState } from "react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { NotFrontKind } from "../api/types.gen";
import { FAR_PLATE, type NewAnswer } from "../lib/checkAnswer";
import { PROBLEM_TEXT, problemWith } from "../lib/captureReview";
import type { EditableBox } from "../lib/editableBox";
import { isValidPlate, tidyPlate } from "../lib/review";
import { useCheckKeys } from "../lib/useCheckKeys";
import { PlateZoom } from "./PlateZoom";

interface Props {
  boxes: readonly EditableBox[];
  /** The enlarged plate, when there is a plate box. */
  zoom: { url: string; width: number; height: number; rect: EditableBox["rect"] } | null;
  /** What the gate read, offered as a start for the typed plate. */
  gateRead: string | null;
  saving: boolean;
  editorLink: string;
  selected: number | null;
  onAnswer: (answer: NewAnswer) => void;
  onDeleteBox: () => void;
  onSkip: () => void;
  onUndo: () => void;
}

const NOT_FRONT: readonly { key: string; kind: NotFrontKind; label: string }[] = [
  { key: "3", kind: "rear", label: "3  Back of the vehicle" },
  { key: "4", kind: "side", label: "4  Side of the vehicle" },
  { key: "5", kind: "no_vehicle", label: "5  No vehicle" },
];

const WHILE_TYPING = ["Escape"];

/** Five answers about a new capture, then the plate when the vehicle is close enough. */
export function NewPanel({ boxes, zoom, gateRead, saving, editorLink, selected, onAnswer, onDeleteBox, onSkip, onUndo }: Props) {
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const problem = problemWith(true, true, null, boxes, FAR_PLATE);
  const typed = tidyPlate(text);

  const front = (near: boolean) => {
    if (problem || saving) return;
    if (near) setTyping(true);
    else onAnswer({ kind: "front", near: false, plate: FAR_PLATE, boxes });
  };
  const notFront = (why: NotFrontKind) => !saving && onAnswer({ kind: "not_front", why });
  const save = (plate: { text: string; unreadable: boolean }) => !saving && onAnswer({ kind: "front", near: true, plate, boxes });

  useCheckKeys(
    typing
      ? { Escape: () => setTyping(false), z: () => undefined }
      : { "1": () => front(true), "2": () => front(false), "3": () => notFront("rear"), "4": () => notFront("side"), "5": () => notFront("no_vehicle"), s: onSkip, z: onUndo },
    WHILE_TYPING,
  );

  if (typing)
    return (
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (isValidPlate(typed)) save({ text: typed, unreadable: false });
        }}
      >
        <h2 className="text-lg font-semibold">Type the plate</h2>
        {zoom && <PlateZoom imageUrl={zoom.url} imageWidth={zoom.width} imageHeight={zoom.height} rect={zoom.rect} />}
        <Input ref={field} value={text} onChange={(e) => setText(e.target.value)} aria-label="Plate" autoFocus autoComplete="off" inputMode="text" className="h-12 font-mono text-lg" />
        <div className="grid grid-cols-2 gap-3">
          <Button type="submit" size="lg" className="h-auto min-h-14 whitespace-normal py-2 text-base" disabled={saving || !isValidPlate(typed)}>
            {saving ? "Saving..." : "Save"}
          </Button>
          <Button type="button" size="lg" variant="outline" className="h-auto min-h-14 whitespace-normal py-2 text-base" disabled={saving} onClick={() => save(FAR_PLATE)}>
            Can't read it
          </Button>
        </div>
        <div className="flex flex-wrap gap-2">
          {gateRead && (
            <Button type="button" variant="outline" disabled={saving} onClick={() => setText(gateRead)}>
              Use {gateRead} (gate read)
            </Button>
          )}
          <Button type="button" variant="outline" disabled={saving} onClick={() => setTyping(false)}>
            Change answer (Esc)
          </Button>
        </div>
      </form>
    );

  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">What is this?</h2>
      {problem && (
        <div className="space-y-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <p>{problem === "no-front" ? "There is no front box. Open the full editor to draw one." : PROBLEM_TEXT[problem]}</p>
          {selected !== null && (
            <Button type="button" variant="outline" size="sm" onClick={onDeleteBox}>
              Delete box
            </Button>
          )}
        </div>
      )}
      <div className="grid grid-cols-2 gap-3">
        <Button type="button" size="lg" className="h-auto min-h-14 whitespace-normal py-2 text-base" disabled={saving || problem !== null} onClick={() => front(true)}>
          1  Front, close enough
        </Button>
        <Button type="button" size="lg" variant="outline" className="h-auto min-h-14 whitespace-normal py-2 text-base" disabled={saving || problem !== null} onClick={() => front(false)}>
          2  Front, too far
        </Button>
        {NOT_FRONT.map((one) => (
          <Button key={one.key} type="button" size="lg" variant="outline" className="h-auto min-h-14 whitespace-normal py-2 text-base" disabled={saving} onClick={() => notFront(one.kind)}>
            {saving ? "Saving..." : one.label}
          </Button>
        ))}
      </div>
      <p className="text-sm text-muted-foreground">A dirty or hidden plate still counts as close enough.</p>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" disabled={saving} onClick={onSkip}>
          Skip (S)
        </Button>
        <Button asChild variant="outline">
          <Link to={editorLink} onClick={onSkip}>
            Full editor
          </Link>
        </Button>
      </div>
    </div>
  );
}
