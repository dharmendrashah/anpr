import { useCallback, useEffect, useState } from "react";
import type { ImageView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { ReviewEditor, type ReviewDraft } from "../components/ReviewEditor";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { oneOf, useQueryState } from "../lib/urlState";
import { PaceStats } from "../components/PaceStats";
import { reviewTimer } from "../lib/reviewTimer";

const QUEUES = [
  { value: "proposed", label: "To review (least sure first)" },
  { value: "audit", label: "AI audit" },
  { value: "new", label: "No proposals" },
  { value: "needs_plate", label: "Reviewed, plate number missing" },
  { value: "reviewed", label: "Reviewed (newest first)" },
  { value: "golden", label: "Golden set" },
  { value: "auto_accepted", label: "Auto-accepted" },
  { value: "unusable", label: "Rejected (no vehicle front)" },
] as const;

const PAGE = 20;
const REVIEW_DEFAULTS = { queue: "proposed" };
const HISTORY = 30; // how many decisions of this session can be stepped back through

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

export function Review() {
  const api = useApi();
  // which queue is open lives in the address, so a link opens the same queue
  const [query, setQuery] = useQueryState(REVIEW_DEFAULTS);
  const queue = oneOf(query.queue, QUEUES.map((q) => q.value), "proposed") as string;
  const setQueue = (next: string) => setQuery({ queue: next });
  const [images, setImages] = useState<ImageView[]>([]);
  const [total, setTotal] = useState(0);
  // Unsaved edits, one per image id, so an image never shows another one's boxes and an edit
  // survives a step to another image (L14).
  const [drafts, setDrafts] = useState<Record<string, ReviewDraft>>({});
  const [history, setHistory] = useState<ImageView[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [, setPaceTick] = useState(0); // the stopwatch lives outside React; this redraws its numbers

  const current = images[0];
  const dropDraft = (id: string) =>
    setDrafts((all) => {
      const { [id]: _gone, ...rest } = all;
      return rest;
    });

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const page = await api.images({ status: queue, limit: PAGE });
      setImages(page.items);
      setTotal(page.total);
    } catch (e) {
      setError(message(e));
    } finally {
      setLoading(false);
    }
  }, [api, queue]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => () => reviewTimer.abandon(), []); // leaving the page ends any running image

  const saved = useCallback(
    (done: ImageView) => {
      dropDraft(done.id);
      const rest = images.slice(1);
      setHistory((h) => [done, ...h.filter((i) => i.id !== done.id)].slice(0, HISTORY));
      // in the "reviewed" queue the image stays; elsewhere it leaves the queue
      setImages(queue === "reviewed" ? [...rest, done] : rest);
      setTotal((n) => (queue === "reviewed" ? n : n - 1));
      if (rest.length === 0 && queue !== "reviewed") void load();
    },
    [images, load, queue],
  );

  const goBack = useCallback(() => {
    const [last, ...older] = history;
    if (!last) return;
    setHistory(older);
    dropDraft(last.id); // start from what was saved, not from an old edit
    setImages((list) => [last, ...list.filter((i) => i.id !== last.id)]);
    setTotal((n) => (queue === "reviewed" ? n : n + 1));
  }, [history, queue]);

  const sentBack = useCallback(
    (done: ImageView) => {
      setHistory((h) => h.filter((i) => i.id !== done.id));
      dropDraft(done.id);
      setImages((list) => list.slice(1));
      setTotal((n) => (queue === "proposed" ? n : Math.max(0, n - 1)));
    },
    [queue],
  );

  const skip = useCallback(() => {
    setImages((list) => (list.length > 1 ? [...list.slice(1), ...list.slice(0, 1)] : list));
  }, []);

  const nativeSelect =
    "h-10 w-full rounded-md border border-input bg-background px-3 text-sm shadow-xs outline-none focus-visible:ring-2 focus-visible:ring-ring";

  return (
    <div className="flex flex-col gap-4 pb-24 lg:pb-0">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">Review images</h2>
          <p className="text-sm text-muted-foreground">
            Check the boxes the AI drew. Fix them if needed, then accept.
          </p>
        </div>
        <label className="block w-full text-sm sm:w-72">
          <span className="mb-1 block font-medium">Queue</span>
          <select className={nativeSelect} value={queue} onChange={(e) => setQueue(e.target.value)}>
            {QUEUES.map((q) => (
              <option key={q.value} value={q.value}>
                {q.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <PaceStats
        stats={reviewTimer.stats(queue)}
        onReset={() => {
          reviewTimer.reset(queue);
          setPaceTick((n) => n + 1);
        }}
      />

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {current ? (
        <ReviewEditor
          key={current.id}
          image={current}
          queue={queue}
          draft={drafts[current.id]}
          onDraftChange={(draft) => setDrafts((all) => ({ ...all, [current.id]: draft }))}
          canGoBack={history.length > 0}
          onSaved={saved}
          onSkip={skip}
          onBack={goBack}
          onSentBack={sentBack}
          onGoldenChanged={(updated) => setImages((list) => list.map((image, i) => (i === 0 ? updated : image)))}
          onPace={() => setPaceTick((n) => n + 1)}
        />
      ) : (
        <Card className="overflow-hidden py-0">
          {loading ? (
            <Skeleton className="aspect-video w-full" />
          ) : (
            <CardContent className="py-16 text-center text-muted-foreground">Nothing in this queue.</CardContent>
          )}
        </Card>
      )}
      <Card>
        <CardHeader>
          <CardTitle className="text-base">This queue</CardTitle>
          <CardDescription>{total} images in this queue</CardDescription>
        </CardHeader>
      </Card>
    </div>
  );
}
