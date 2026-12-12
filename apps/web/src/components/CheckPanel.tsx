import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import type { Distance } from "../lib/checkAnswer";
import type { Notice } from "../lib/useCheckSession";
import { RunNotice } from "./RunParts";

interface Props {
  /** An answer is being saved. */
  saving: boolean;
  /** Nothing can be answered yet: the picture has not loaded. */
  waiting: boolean;
  /** Where to fix the boxes or say it is not a front. */
  editorLink: string;
  notice: Notice | null;
  canUndo: boolean;
  onAnswer: (distance: Distance) => void;
  onSkip: () => void;
  onUndo: () => void;
}

/** The one question about the picture on show, and what happened to the last answer. */
export function CheckPanel({ saving, waiting, editorLink, notice, canUndo, onAnswer, onSkip, onUndo }: Props) {
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Is the vehicle close enough for its plate to be read?</h2>
      <div className="grid grid-cols-2 gap-3">
        <Button type="button" size="lg" className="h-auto min-h-14 whitespace-normal py-2 text-base" disabled={saving || waiting} onClick={() => onAnswer("close")}>
          {saving ? "Saving..." : "1  Yes, close enough"}
        </Button>
        <Button type="button" size="lg" variant="outline" className="h-auto min-h-14 whitespace-normal py-2 text-base" disabled={saving || waiting} onClick={() => onAnswer("far")}>
          {saving ? "Saving..." : "2  No, too far"}
        </Button>
      </div>
      <p className="text-sm text-muted-foreground">A dirty or hidden plate still counts as close enough.</p>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" disabled={saving} onClick={onSkip}>
          Skip (S)
        </Button>
        <Button asChild variant="outline">
          <Link to={editorLink} onClick={onSkip}>
            3  Not a front, or the boxes are wrong
          </Link>
        </Button>
      </div>
      <RunNotice notice={notice} canUndo={canUndo} onUndo={onUndo} />
    </div>
  );
}
