import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import type { ImageView } from "../api/types.gen";
import { savedPlate } from "../lib/checkAnswer";
import type { Notice } from "../lib/useCheckSession";
import { plateToShow, startingBoxes } from "../lib/review";
import { PlateZoom } from "./PlateZoom";

/** The saved plate next to its enlarged crop, so the person can tell at a glance what was typed. */
export function PlateLine({ image }: { image: ImageView }) {
  const saved = savedPlate(image);
  const shown = plateToShow(startingBoxes(image), null);
  return (
    <div className="grid gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] sm:items-center">
      {shown ? (
        <PlateZoom imageUrl={image.url} imageWidth={image.width} imageHeight={image.height} rect={shown.rect} />
      ) : (
        <p className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">No plate box on this picture.</p>
      )}
      <p className="text-base">
        Plate: <span className="font-mono text-lg font-semibold">{saved.unreadable ? "cannot be read" : saved.text || "not typed"}</span>
      </p>
    </div>
  );
}

export function PictureFailed({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="space-y-2 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-900">
      <p>The picture did not load: {message}</p>
      <Button type="button" variant="outline" size="sm" onClick={onRetry}>
        Try again
      </Button>
    </div>
  );
}

export const PictureLoading = () => <div role="status" className="aspect-video w-full animate-pulse rounded-md bg-muted" aria-label="Loading the picture" />;

/** Nothing to show: still reading, failed to read, or nothing is waiting. */
export function Done({ reading, error, onRetry }: { reading: boolean; error: string | null; onRetry: () => void }) {
  if (error !== null)
    return (
      <div role="alert" className="space-y-2 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-900">
        <p>Could not read the list: {error}</p>
        <Button type="button" variant="outline" size="sm" onClick={onRetry}>
          Try again
        </Button>
      </div>
    );
  if (reading) return <p className="text-sm text-muted-foreground">Loading the next picture...</p>;
  return (
    <div className="space-y-2 rounded-md border p-6">
      <p className="text-lg font-semibold">All done. Nothing is waiting here.</p>
      <Button asChild variant="outline">
        <Link to="/check">Back to the lists</Link>
      </Button>
    </div>
  );
}

const NOTICE_TONE = {
  saved: "border-emerald-300 bg-emerald-50 text-emerald-900",
  info: "border-border bg-muted text-foreground",
  error: "border-red-300 bg-red-50 text-red-900",
} as const;

/** What happened to the last answer, with Undo after a save. */
export function RunNotice({ notice, canUndo, onUndo }: { notice: Notice | null; canUndo: boolean; onUndo: () => void }) {
  if (!notice) return null;
  return (
    <div role="status" className={`flex items-center justify-between gap-3 rounded-md border p-3 text-base ${NOTICE_TONE[notice.tone]}`}>
      <span>{notice.text}</span>
      {canUndo && notice.tone === "saved" && (
        <Button type="button" variant="outline" onClick={onUndo}>
          Undo (Z)
        </Button>
      )}
    </div>
  );
}

interface HeaderProps {
  title: string;
  counts: readonly string[];
  /** The other queue, when it has work. */
  switchTo: { label: string; to: string } | null;
}

export function RunHeader({ title, counts, switchTo }: HeaderProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p className="text-sm text-muted-foreground" data-testid="run-counts">
        {title} · {counts.join(" · ")}
      </p>
      <div className="flex gap-2">
        {switchTo && (
          <Button asChild variant="outline" size="sm">
            <Link to={switchTo.to}>{switchTo.label}</Link>
          </Button>
        )}
        <Button asChild variant="outline" size="sm">
          <Link to="/check">Lists and tools</Link>
        </Button>
      </div>
    </div>
  );
}
