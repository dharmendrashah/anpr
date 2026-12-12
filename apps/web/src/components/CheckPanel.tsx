import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import type { NotFrontKind } from "../api/types.gen";
import type { MissingAnswer } from "../lib/checkAnswer";
import type { Notice } from "../lib/useCheckSession";
import { RunNotice } from "./RunParts";

interface Props {
  /** An answer is being saved. */
  saving: boolean;
  /** Nothing can be answered yet: the picture has not loaded. */
  waiting: boolean;
  /** Where to fix the boxes. */
  editorLink: string;
  notice: Notice | null;
  canUndo: boolean;
  onAnswer: (answer: MissingAnswer) => void;
  onSkip: () => void;
  onUndo: () => void;
}

export const NOT_FRONT_BUTTONS: readonly { key: string; why: NotFrontKind; label: string }[] = [
  { key: "3", why: "rear", label: "3  Back of the vehicle" },
  { key: "4", why: "side", label: "4  Side of the vehicle" },
  { key: "5", why: "no_vehicle", label: "5  No vehicle" },
];

const BIG = "h-auto min-h-14 whitespace-normal py-2 text-base";

/** The question about the picture on show, and what happened to the last answer. */
export function CheckPanel({ saving, waiting, editorLink, notice, canUndo, onAnswer, onSkip, onUndo }: Props) {
  const off = saving || waiting;
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Is the vehicle close enough for its plate to be read?</h2>
      <div className="grid grid-cols-2 gap-3">
        <Button type="button" size="lg" className={BIG} disabled={off} onClick={() => onAnswer({ kind: "near", distance: "close" })}>
          {saving ? "Saving..." : "1  Yes, close enough"}
        </Button>
        <Button type="button" size="lg" variant="outline" className={BIG} disabled={off} onClick={() => onAnswer({ kind: "near", distance: "far" })}>
          {saving ? "Saving..." : "2  No, too far"}
        </Button>
      </div>
      <p className="text-sm text-muted-foreground">A dirty or hidden plate still counts as close enough.</p>
      <h3 className="text-sm font-medium">Or this is not the front of a vehicle:</h3>
      <div className="grid grid-cols-2 gap-3">
        {NOT_FRONT_BUTTONS.map((one) => (
          <Button key={one.key} type="button" size="lg" variant="outline" className={BIG} disabled={off} onClick={() => onAnswer({ kind: "not_front", why: one.why })}>
            {one.label}
          </Button>
        ))}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" disabled={saving} onClick={onSkip}>
          Skip (S)
        </Button>
        <Button asChild variant="outline">
          <Link to={editorLink} onClick={onSkip}>
            Boxes are wrong: open the full editor
          </Link>
        </Button>
      </div>
      <RunNotice notice={notice} canUndo={canUndo} onUndo={onUndo} />
    </div>
  );
}
