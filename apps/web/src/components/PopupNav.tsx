import { ArrowLeft, ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";

/** Where the open popup sits in the list it was opened from, and the ids on either side. */
export interface PopupNav {
  previousId: string | null;
  nextId: string | null;
  position: string;
}

/** The Previous and Next buttons every popup carries, with where it is in the list. */
export function PopupBar({
  previousId,
  nextId,
  position,
  disabled = false,
  onGo,
}: {
  previousId: string | null;
  nextId: string | null;
  position: string;
  disabled?: boolean;
  onGo: (id: string | null) => void;
}) {
  return (
    <div className="flex items-center gap-2 pr-10">
      <Button type="button" size="sm" variant="outline" disabled={previousId === null || disabled} onClick={() => onGo(previousId)}>
        <ArrowLeft /> Previous
      </Button>
      <Button type="button" size="sm" variant="outline" disabled={nextId === null || disabled} onClick={() => onGo(nextId)}>
        Next <ArrowRight />
      </Button>
      <span className="text-sm text-muted-foreground">{position}</span>
    </div>
  );
}
