import { useEffect, useRef, useState } from "react";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { ApiError, type ImageQuery } from "../api/client";
import type { ImageDetail, ImageView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { preload, stableLink } from "../lib/cache";
import { PAGE_SIZE, hidesPlate, isDirty, leavesQueue } from "../lib/review";
import { withDeviceBoxes } from "../lib/captureReview";
import { useCapture } from "../lib/useCapture";
import { retryOnce429 } from "../lib/retry";
import { PaceStats } from "./PaceStats";
import { reviewTimer } from "../lib/reviewTimer";
import { ReviewEditor, type DraftChange, type ReviewDraft } from "./ReviewEditor";

const NEAR_END = 3; // rows from the end of the loaded list at which the next page is fetched
const AHEAD = 2; // pictures fetched ahead of the open one
const LEAVE_PROMPT = "This image has changes you have not saved. They stay on this page until you reload it. Leave anyway?";

/** What the page keeps for the popup, so it survives the popup closing. */
export interface ReviewSession {
  saved: Record<string, ImageView>;
  drafts: Record<string, ReviewDraft>;
  history: readonly string[];
  setDraft: (id: string, change: DraftChange) => void;
  /** A decision was saved: keep the copy, add it to the history, drop its draft. */
  recordSaved: (image: ImageView) => void;
  /** Keep a newer copy of an image without making it a step in the history. */
  update: (image: ImageView) => void;
  forget: (id: string) => void;
  popHistory: () => string | undefined;
  onPace: () => void;
}

interface Props {
  openId: string;
  /** The page's rows at the moment the popup opened. This list is frozen while the popup is open. */
  items: readonly ImageView[];
  /** Where the first item sits in the whole list (zero based), and how long the whole list was. */
  base: number;
  total: number;
  queue: string;
  filters: ImageQuery;
  session: ReviewSession;
  /** One image on its own, opened from a list that is not a review queue: no Previous or Next, and a save closes the popup. */
  alone?: boolean;
  onOpen: (id: string) => void;
  onClose: () => void;
}

type Outside = { id: string; detail: ImageDetail } | { id: string; missing: true } | null;

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

/** One image in a popup, with the images before and after it, opened by `?open=<id>`. */
export function ReviewDialog({ openId, items, base, total, queue, filters, session, alone = false, onOpen, onClose }: Props) {
  const api = useApi();
  const [frozen, setFrozen] = useState<readonly ImageView[]>(items);
  const [outside, setOutside] = useState<Outside>(null);
  const [urls, setUrls] = useState<Record<string, string>>({});
  const [justSaved, setJustSaved] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const left = useRef(new Set<string>()); // saved here and gone from this queue
  const asked = useRef(-1); // the loaded length at which the next page was last asked for
  const refreshed = useRef(new Set<string>());
  const content = useRef<HTMLDivElement>(null);
  const editorEscape = useRef<(() => boolean) | null>(null);

  // No button holds the focus after a move, so Enter accepts the image instead of pressing it.
  useEffect(() => {
    const active = document.activeElement;
    // the editor puts the cursor in its plate field; leave it there
    if (!(active instanceof HTMLInputElement && content.current?.contains(active))) content.current?.focus();
    setNote(null);
  }, [openId]);

  const index = frozen.findIndex((image) => image.id === openId);
  const inList = index >= 0;
  const detail = outside && "detail" in outside && outside.id === openId ? outside.detail : null;
  const missing = outside !== null && "missing" in outside && outside.id === openId;

  useEffect(() => {
    if (inList) return;
    let live = true;
    retryOnce429(() => api.image(openId, filters))
      .then((found) => {
        if (live) setOutside({ id: openId, detail: { ...found, url: stableLink(found.id, found.url) ?? found.url } });
      })
      .catch((e: unknown) => {
        if (!live) return;
        if (e instanceof ApiError && e.status === 404) setOutside({ id: openId, missing: true });
        else setProblem(message(e));
      });
    return () => {
      live = false;
    };
    // the filters stand for everything in the address
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, openId, inList, JSON.stringify(filters)]);

  useEffect(() => {
    if (!inList) return;
    for (const next of frozen.slice(index + 1, index + 1 + AHEAD)) preload(next.url);
  }, [frozen, index, inList]);

  useEffect(() => {
    if (!inList || index < frozen.length - NEAR_END) return;
    if (base + frozen.length >= total || asked.current === frozen.length) return;
    asked.current = frozen.length;
    const offset = Math.max(0, base + frozen.length - left.current.size);
    let live = true;
    retryOnce429(() => api.images({ ...filters, limit: PAGE_SIZE, offset }))
      .then((page) => {
        if (!live) return;
        const known = new Set(frozen.map((image) => image.id));
        const more = page.items
          .filter((image) => !known.has(image.id) && !left.current.has(image.id))
          .map((image) => ({ ...image, url: stableLink(image.id, image.url) ?? image.url }));
        for (const image of more.slice(0, AHEAD)) preload(image.url);
        setFrozen((now) => [...now, ...more]);
      })
      .catch((e: unknown) => {
        console.warn("review: next page failed", e);
        asked.current = -1; // try again the next time the person moves
      });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, base, frozen, index, inList, total]);

  const found: ImageView | undefined = session.saved[openId] ?? frozen[index] ?? detail ?? undefined;
  const view = found && urls[openId] ? { ...found, url: urls[openId] } : found;

  const previousId = alone ? null : inList ? (frozen[index - 1]?.id ?? null) : detail?.in_list ? detail.previous_id : null;
  const nextId = alone ? null : inList ? (frozen[index + 1]?.id ?? null) : detail?.in_list ? detail.next_id : null;
  const afterSave = (): string | null => {
    if (!inList) return nextId;
    return frozen.slice(index + 1).find((image) => !left.current.has(image.id))?.id ?? null;
  };

  const [retry, setRetry] = useState(0);
  const capture = useCapture(view?.event_id ?? null, retry);
  // With no boxes a person drew, a picture with a capture starts from the device's boxes.
  const shown =
    view && capture.kind === "ready" && !hidesPlate(view, queue) && !view.exam ? withDeviceBoxes(view, capture.event) : view;

  const dirty = shown !== undefined && isDirty(shown, queue, session.drafts[shown.id]);
  const mayLeave = () => !dirty || window.confirm(LEAVE_PROMPT);
  const goTo = (id: string | null) => {
    if (id !== null && !saving && mayLeave()) {
      reviewTimer.abandon(); // the time on this image is not a sample once the person leaves it
      setJustSaved(null);
      setProblem(null);
      setNote(null);
      onOpen(id);
    }
  };
  const close = () => {
    if (!saving && mayLeave()) onClose();
  };

  const kept = (done: ImageView): ImageView => ({ ...done, url: view?.url ?? done.url });
  const moveOn = (target: string | null) => (target === null ? onClose() : onOpen(target));

  const saved = (done: ImageView) => {
    const blind = queue === "audit" || view?.audit_pending === true;
    session.recordSaved(kept(done));
    if (leavesQueue(queue, done)) left.current.add(done.id);
    if (alone) {
      onClose();
      return;
    }
    const target = afterSave();
    if (blind || target === null) setJustSaved(done.id); // the panel says Saved, and the end of the list
    else onOpen(target);
  };

  const sentBack = (done: ImageView) => {
    session.forget(done.id);
    session.update(kept(done));
    if (queue !== "proposed") left.current.add(done.id);
    moveOn(afterSave());
  };

  const back = () => {
    if (saving || !mayLeave()) return;
    reviewTimer.abandon();
    const id = session.popHistory();
    if (id === undefined) return;
    session.forget(id);
    setJustSaved(null);
    setProblem(null);
    onOpen(id);
  };

  const pictureFailed = () => {
    if (!view || refreshed.current.has(view.id)) return;
    refreshed.current.add(view.id);
    const id = view.id;
    retryOnce429(() => api.image(id))
      .then((fresh) => setUrls((now) => ({ ...now, [id]: fresh.url })))
      .catch((e: unknown) => setProblem(message(e)));
  };

  const position = alone
    ? ""
    : inList
    ? `Image ${base + index + 1} of ${total}`
    : detail === null
      ? ""
      : detail.in_list
        ? "On another page"
        : "Not in this list";

  return (
    <Dialog open onOpenChange={(now) => !now && close()}>
      <DialogContent
        ref={content}
        tabIndex={-1}
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          content.current?.focus();
        }}
        onEscapeKeyDown={(event) => {
          // Esc in the plate field leaves the field; the next Esc closes the popup
          if (editorEscape.current?.()) {
            event.preventDefault(); // the editor used Esc to cancel its `r` prompt
            return;
          }
          const active = document.activeElement;
          if (active instanceof HTMLElement && active.dataset.leaveOnEscape !== undefined) {
            event.preventDefault();
            content.current?.focus();
          }
        }}
        className="max-h-[92vh] overflow-y-auto sm:max-w-6xl"
        aria-describedby={undefined}
      >
        <DialogTitle className="sr-only">Review image</DialogTitle>
        <DialogDescription className="sr-only">The picture, its boxes and the plate number.</DialogDescription>
        {!alone && (
          <div className="flex items-center gap-2 pr-10">
            <Button type="button" size="sm" variant="outline" disabled={previousId === null || saving} onClick={() => goTo(previousId)}>
              <ArrowLeft /> Previous
            </Button>
            <Button type="button" size="sm" variant="outline" disabled={nextId === null || saving} onClick={() => goTo(nextId)}>
              Next <ArrowRight />
            </Button>
            <span className="text-sm text-muted-foreground">{position}</span>
          </div>
        )}
        <PaceStats
          stats={reviewTimer.stats(queue)}
          onReset={() => {
            reviewTimer.reset(queue);
            session.onPace();
          }}
        />
        {note && <p className="text-sm text-muted-foreground">{note}</p>}
        {problem && (
          <Alert variant="destructive">
            <AlertDescription>{problem}</AlertDescription>
          </Alert>
        )}
        {missing ? (
          <div className="space-y-3 py-10 text-center">
            <p>Image not found.</p>
            <Button type="button" variant="outline" onClick={onClose}>
              Back to the list
            </Button>
          </div>
        ) : !view ? (
          <Skeleton className="aspect-video w-full" />
        ) : justSaved === view.id ? (
          <div className="space-y-3 py-10 text-center">
            <p className="font-medium">Saved.</p>
            {afterSave() === null && <p className="text-sm text-muted-foreground">End of this list.</p>}
            <div className="flex justify-center gap-2">
              <Button type="button" autoFocus disabled={afterSave() === null} onClick={() => goTo(afterSave())}>
                Next image <ArrowRight />
              </Button>
              <Button type="button" variant="outline" onClick={onClose}>
                Close
              </Button>
            </div>
          </div>
        ) : capture.kind === "loading" ? (
          <Skeleton className="aspect-video w-full" />
        ) : capture.kind === "failed" ? (
          <Alert variant="destructive">
            <AlertDescription className="flex flex-wrap items-center gap-3">
              The gate's capture could not be read ({capture.message}). Saving is off, so the capture is not left unchecked.
              <Button type="button" size="sm" variant="outline" onClick={() => setRetry((n) => n + 1)}>
                Try again
              </Button>
            </AlertDescription>
          </Alert>
        ) : (
          <ReviewEditor
            key={view.id}
            image={shown ?? view}
            capture={capture.kind === "ready" ? capture.event : null}
            onPrevious={() => goTo(previousId)}
            queue={queue}
            draft={session.drafts[view.id]}
            onDraftChange={(change) => session.setDraft(view.id, change)}
            canGoBack={session.history.length > 0}
            onSaved={saved}
            onSkip={() => (alone ? close() : nextId === null ? setNote("End of this list.") : goTo(nextId))}
            onBack={back}
            onSentBack={sentBack}
            onGoldenChanged={(updated) => session.update(kept(updated))}
            onPace={session.onPace}
            onPictureError={pictureFailed}
            onBusy={setSaving}
            escape={editorEscape}
            onReload={async () => {
              const fresh = await retryOnce429(() => api.image(view.id));
              session.forget(view.id);
              session.update({ ...fresh, url: view.url });
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
