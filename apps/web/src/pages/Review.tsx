import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ImageView, QueueCounts } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Filter } from "../components/Filter";
import { PaceStats } from "../components/PaceStats";
import { ReviewDialog, type ReviewSession } from "../components/ReviewDialog";
import type { ReviewDraft } from "../components/ReviewEditor";
import { ReviewTable } from "../components/ReviewTable";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { pages, stableLink } from "../lib/cache";
import { PAGE_SIZE, QUEUES, REVIEW_DEFAULTS, SORTS, parseReviewQuery, toImageFilters } from "../lib/review";
import { retryOnce429 } from "../lib/retry";
import { reviewTimer } from "../lib/reviewTimer";
import { useQueryState } from "../lib/urlState";

const HISTORY = 30; // how many decisions of this session can be stepped back through
const SEARCH_WAIT_MS = 400;

interface Listing {
  total: number;
  items: ImageView[];
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

function isListing(value: unknown): value is Listing {
  return (
    typeof value === "object" &&
    value !== null &&
    "items" in value &&
    Array.isArray(value.items) &&
    "total" in value &&
    typeof value.total === "number"
  );
}

export function Review() {
  const api = useApi();
  // everything the person chose lives in the address, so a link opens the same list and image
  const [raw, setQuery] = useQueryState(REVIEW_DEFAULTS);
  const view = parseReviewQuery(raw);
  const filters = useMemo(
    () => toImageFilters({ queue: view.queue, device: view.device, rear: view.rear, q: view.q, sort: view.sort }),
    [view.queue, view.device, view.rear, view.q, view.sort],
  );
  const countFilters = useMemo(
    () => toImageFilters({ queue: view.queue, device: view.device, rear: view.rear, q: view.q }, false),
    [view.queue, view.device, view.rear, view.q],
  );
  const offset = (view.page - 1) * PAGE_SIZE;

  const [listing, setListing] = useState<Listing | null>(null);
  const [counts, setCounts] = useState<QueueCounts | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState(view.q);
  const [saved, setSaved] = useState<Record<string, ImageView>>({});
  const [drafts, setDrafts] = useState<Record<string, ReviewDraft>>({});
  const [history, setHistory] = useState<string[]>([]);
  const [, setPaceTick] = useState(0); // the stopwatch lives outside React; this redraws its numbers
  const changed = useRef(false); // something was saved since the list was loaded
  const request = useRef(0);

  const load = useCallback(
    async (fresh: boolean) => {
      const key = JSON.stringify({ filters, offset });
      const hit = fresh ? undefined : pages.get(key);
      if (isListing(hit)) {
        setListing(hit);
        setLoading(false);
        return;
      }
      const mine = ++request.current;
      setLoading(true);
      setError(null);
      try {
        const page = await retryOnce429(() => api.images({ ...filters, limit: PAGE_SIZE, offset }));
        if (mine !== request.current) return;
        const items = page.items.map((image) => ({ ...image, url: stableLink(image.id, image.url) ?? image.url }));
        const value = { total: page.total, items };
        pages.set(key, value);
        setListing(value);
      } catch (e) {
        if (mine === request.current) setError(message(e));
      } finally {
        if (mine === request.current) setLoading(false);
      }
    },
    [api, filters, offset],
  );

  const loadCounts = useCallback(async () => {
    try {
      setCounts(await retryOnce429(() => api.imageCounts(countFilters)));
    } catch (e) {
      // the tabs simply show no numbers; the list's own errors are shown by the list
      console.warn("review: queue counts failed", e);
    }
  }, [api, countFilters]);

  useEffect(() => {
    void load(false);
  }, [load]);

  useEffect(() => {
    void loadCounts();
  }, [loadCounts]);

  useEffect(() => () => reviewTimer.abandon(), []); // leaving the page ends any running image

  useEffect(() => setSearch(view.q), [view.q]); // a link or the Back button changed the search

  useEffect(() => {
    if (search === view.q) return;
    const wait = setTimeout(() => setQuery({ q: search, page: "" }, { replace: true }), SEARCH_WAIT_MS);
    return () => clearTimeout(wait);
  }, [search, view.q, setQuery]);

  const change = (patch: Partial<typeof REVIEW_DEFAULTS>) => setQuery({ ...patch, page: "" });
  const open = (id: string) => setQuery({ open: id });
  const move = (id: string) => setQuery({ open: id }, { replace: true });
  const close = () => {
    reviewTimer.abandon(); // the time spent on the last image is not a sample
    setQuery({ open: "" }, { replace: true });
    if (changed.current) {
      changed.current = false;
      void load(true);
    }
  };

  const session: ReviewSession = {
    saved,
    drafts,
    history,
    setDraft: (id, change) => setDrafts((all) => ({ ...all, [id]: change(all[id]) })),
    recordSaved: (image) => {
      setSaved((all) => ({ ...all, [image.id]: image }));
      setHistory((all) => [image.id, ...all.filter((id) => id !== image.id)].slice(0, HISTORY));
      setDrafts(({ [image.id]: _gone, ...rest }) => rest);
      pages.clear();
      changed.current = true;
      void loadCounts();
    },
    update: (image) => {
      setSaved((all) => ({ ...all, [image.id]: image }));
      pages.clear();
      changed.current = true;
      void loadCounts();
    },
    forget: (id) => {
      setHistory((all) => all.filter((other) => other !== id));
      setDrafts(({ [id]: _gone, ...rest }) => rest);
    },
    popHistory: () => {
      const [last, ...older] = history;
      setHistory(older);
      return last;
    },
    onPace: () => setPaceTick((n) => n + 1),
  };

  const items = listing?.items ?? [];
  const total = listing?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const gates = counts?.devices ?? [];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">Review images</h2>
          <p className="text-sm text-muted-foreground">Open an image, check the boxes and the plate, then accept.</p>
        </div>
        <Button type="button" disabled={items.length === 0} onClick={() => items[0] && open(items[0].id)}>
          Start reviewing
        </Button>
      </div>

      <div role="tablist" aria-label="Queues" className="flex flex-wrap gap-1 border-b">
        {QUEUES.map((queue) => (
          <button
            key={queue.value}
            type="button"
            role="tab"
            aria-selected={view.queue === queue.value}
            onClick={() => change({ queue: queue.value })}
            className="-mb-px border-b-2 border-transparent px-3 py-2 text-sm text-muted-foreground aria-selected:border-primary aria-selected:font-medium aria-selected:text-foreground"
          >
            {queue.label}
            {counts && <span className="ml-1.5 tabular-nums text-xs">{counts.queues[queue.value] ?? 0}</span>}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <Filter
          label="Gate"
          value={view.device}
          onChange={(device) => change({ device })}
          options={[{ value: "", label: "All gates" }, ...gates.map((gate) => ({ value: gate, label: gate }))]}
        />
        <Filter
          label="Rear or side box"
          value={view.rear ? "true" : ""}
          onChange={(rear) => change({ rear })}
          options={[
            { value: "", label: "Any" },
            { value: "true", label: "Has one" },
          ]}
        />
        <Filter label="Order" value={view.sort} onChange={(sort) => change({ sort })} options={SORTS} disabled={view.queue === "audit"} />
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Search
          <Input
            type="search"
            className="h-9 w-56 text-sm"
            placeholder="image id or plate"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <Button type="button" variant="outline" onClick={() => void Promise.all([load(true), loadCounts()])}>
          Refresh
        </Button>
      </div>

      {view.open === "" && (
        <PaceStats
          stats={reviewTimer.stats(view.queue)}
          onReset={() => {
            reviewTimer.reset(view.queue);
            setPaceTick((n) => n + 1);
          }}
        />
      )}

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {loading && items.length === 0 ? (
        <Skeleton className="h-64 w-full" />
      ) : items.length === 0 ? (
        <Card>
          <CardContent className="py-16 text-center text-muted-foreground">Nothing in this list.</CardContent>
        </Card>
      ) : (
        <ReviewTable images={items} queue={view.queue} onOpen={open} />
      )}

      <div className="flex items-center justify-between text-sm text-muted-foreground">
        <span>{total} images in this list</span>
        <span className="flex items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={view.page <= 1}
            onClick={() => setQuery({ page: String(view.page - 1) })}
          >
            Previous page
          </Button>
          <span>
            Page {view.page} of {pageCount}
          </span>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={view.page >= pageCount}
            onClick={() => setQuery({ page: String(view.page + 1) })}
          >
            Next page
          </Button>
        </span>
      </div>

      {view.open !== "" && !loading && (
        <ReviewDialog
          openId={view.open}
          items={items}
          base={offset}
          total={total}
          queue={view.queue}
          filters={filters}
          session={session}
          onOpen={move}
          onClose={close}
        />
      )}
    </div>
  );
}
