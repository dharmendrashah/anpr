import type { NotFrontKind } from "../api/types.gen";
import { Button } from "@/components/ui/button";
import type { Answers } from "../lib/review";

interface Props {
  answers: Answers;
  disabled?: boolean;
  onFront: (front: boolean) => void;
  onNear: (near: boolean) => void;
  onKind: (kind: NotFrontKind) => void;
}

const KINDS: readonly { value: NotFrontKind; label: string }[] = [
  { value: "rear", label: "Rear of the vehicle (R)" },
  { value: "side", label: "Side of the vehicle (S)" },
  { value: "no_vehicle", label: "No vehicle (V)" },
];

/** The questions every check asks, the same on the gate list and on the training pictures. */
export function CheckQuestions({ answers, disabled = false, onFront, onNear, onKind }: Props) {
  const { front, near, kind } = answers;
  return (
    <>
      <fieldset className="space-y-2" disabled={disabled}>
        <legend className="text-sm font-medium">Is this the front of the vehicle nearest the camera?</legend>
        <div className="flex gap-2">
          <Button type="button" variant={front === true ? "default" : "outline"} aria-pressed={front === true} onClick={() => onFront(true)}>
            Yes (Y)
          </Button>
          <Button type="button" variant={front === false ? "default" : "outline"} aria-pressed={front === false} onClick={() => onFront(false)}>
            No, a rear or a side (N)
          </Button>
        </div>
      </fieldset>

      {front === false && (
        <fieldset className="space-y-2" disabled={disabled}>
          <legend className="text-sm font-medium">What is it?</legend>
          <div className="flex flex-wrap gap-2">
            {KINDS.map((one) => (
              <Button key={one.value} type="button" variant={kind === one.value ? "default" : "outline"} aria-pressed={kind === one.value} onClick={() => onKind(one.value)}>
                {one.label}
              </Button>
            ))}
          </div>
          <p className="text-xs text-muted-foreground">It is kept as an example of what to ignore. The plate is never read from it.</p>
        </fieldset>
      )}

      {front === true && (
        <fieldset className="space-y-2" disabled={disabled}>
          <legend className="text-sm font-medium">Is it close enough to the gate to read the plate?</legend>
          <div className="flex gap-2">
            <Button type="button" variant={near === true ? "default" : "outline"} aria-pressed={near === true} onClick={() => onNear(true)}>
              Yes, close (C)
            </Button>
            <Button type="button" variant={near === false ? "default" : "outline"} aria-pressed={near === false} onClick={() => onNear(false)}>
              No, too far (F)
            </Button>
          </div>
        </fieldset>
      )}
    </>
  );
}
