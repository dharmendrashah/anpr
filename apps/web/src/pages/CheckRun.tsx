import { Link, useNavigate } from "react-router";
import type { ImageView } from "../api/types.gen";
import { Button } from "@/components/ui/button";
import { CheckPanel } from "../components/CheckPanel";
import { PictureWithBoxes } from "../components/PictureWithBoxes";
import { PlateZoom } from "../components/PlateZoom";
import { checkLink } from "../lib/check";
import { savedPlate } from "../lib/checkAnswer";
import { leftCount } from "../lib/checkQueue";
import { plateToShow, startingBoxes } from "../lib/review";
import { useCheckKeys } from "../lib/useCheckKeys";
import { useCheckSession } from "../lib/useCheckSession";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Fronts nobody said close or far about: one picture, one tap, saved. */
export function CheckRun() {
  const navigate = useNavigate();
  const session = useCheckSession("missing");
  const { queue, picture } = session;
  const item = queue.current;
  const left = leftCount(queue);
  const editorLink = item ? checkLink("gate", { open: item.id }) : checkLink("gate", {});
  const ready = item !== null && picture.kind === "ready";

  useCheckKeys({
    "1": () => ready && void session.answer("close"),
    "2": () => ready && void session.answer("far"),
    s: session.skip,
    z: () => void session.undo(),
    "3": () => {
      if (!item) return;
      session.skip();
      navigate(editorLink);
    },
  });

  const counts = [
    left === null ? null : `about ${left} left`,
    `answered now: ${queue.answered}`,
    queue.skipped > 0 ? `skipped ${queue.skipped}` : null,
    queue.frozen > 0 ? `${plural(queue.frozen, "reference picture", "reference pictures")} not shown` : null,
  ].filter((part): part is string => part !== null);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-muted-foreground" data-testid="run-counts">
          Fronts with no close-or-far answer · {counts.join(" · ")}
        </p>
        <Button asChild variant="outline" size="sm">
          <Link to="/check">Lists and tools</Link>
        </Button>
      </div>

      {item === null ? (
        <Done reading={session.reading} error={session.readError} onRetry={session.reload} />
      ) : (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <div className="space-y-3">
            {picture.kind === "ready" ? (
              <>
                <PictureWithBoxes image={picture.image} />
                <PlateLine image={picture.image} />
              </>
            ) : picture.kind === "failed" ? (
              <div role="alert" className="space-y-2 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-900">
                <p>The picture did not load: {picture.message}</p>
                <Button type="button" variant="outline" size="sm" onClick={session.reload}>
                  Try again
                </Button>
              </div>
            ) : (
              <div role="status" className="aspect-video w-full animate-pulse rounded-md bg-muted" aria-label="Loading the picture" />
            )}
          </div>
          <CheckPanel
            saving={session.busy}
            waiting={!ready}
            editorLink={editorLink}
            notice={session.notice}
            canUndo={session.canUndo}
            onAnswer={(distance) => void session.answer(distance)}
            onSkip={session.skip}
            onUndo={() => void session.undo()}
          />
        </div>
      )}
    </div>
  );
}

function PlateLine({ image }: { image: ImageView }) {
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

function Done({ reading, error, onRetry }: { reading: boolean; error: string | null; onRetry: () => void }) {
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
