import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import type { ImageView, ModelTypeSummary } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Filter } from "../components/Filter";
import { ReviewDialog } from "../components/ReviewDialog";
import { BoxOverlay } from "../components/BoxOverlay";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { stableLink } from "../lib/cache";
import { GOLDEN_WARNING } from "../lib/captureReview";
import { TESTED, goldenVersionOf, partRows, scoredOn, shortName, testedBy } from "../lib/golden";
import { modelLabel } from "../lib/modelTypes";
import { PAGE_SIZE, boxSummary, toImageFilters } from "../lib/review";
import { retryOnce429 } from "../lib/retry";
import { reviewTimer } from "../lib/reviewTimer";
import { clock } from "../lib/time";
import { modelScore } from "../lib/trainingWords";
import { useQueryState } from "../lib/urlState";
import { useReviewSession } from "../lib/useReviewSession";

const GOLDEN_DEFAULTS = { device: "", q: "", page: "1", open: "" };
const SEARCH_WAIT_MS = 400;
const QUEUE = "golden";
const DEFAULT_TARGET = 300;

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

interface Listing {
  total: number;
  items: ImageView[];
}

function Scores({ types }: { types: readonly ModelTypeSummary[] }) {
  const rows = TESTED.map((test) => ({ test, type: types.find((t) => t.task === test.task) }));
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">How the models did on the golden set</CardTitle>
        <CardDescription>
          One test for each model. Compare a chosen version with a newer run only when both were scored on the same set (the Set column).
        </CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Test</TableHead>
              <TableHead>Version</TableHead>
              <TableHead>Pictures scored</TableHead>
              <TableHead>Score</TableHead>
              <TableHead className="hidden sm:table-cell">Set</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.flatMap(({ test, type }) => {
              const versions = [
                { name: "Chosen", model: type?.chosen ?? null },
                { name: "Newest run", model: type?.newest_candidate ?? null },
              ].filter((entry) => entry.model !== null && (entry.name === "Chosen" || entry.model.id !== type?.chosen?.id));
              if (versions.length === 0) {
                return [
                  <TableRow key={test.task}>
                    <TableCell>
                      <Link to={`/training/${test.task}`} className="underline-offset-4 hover:underline">{test.label}</Link>
                    </TableCell>
                    <TableCell colSpan={4} className="text-muted-foreground">No version yet.</TableCell>
                  </TableRow>,
                ];
              }
              return versions.map(({ name, model }) => (
                <TableRow key={`${test.task}-${name}`}>
                  <TableCell>
                    <Link to={`/training/${test.task}`} className="underline-offset-4 hover:underline">{test.label}</Link>
                  </TableCell>
                  <TableCell>
                    {name}: v{model?.version}
                  </TableCell>
                  <TableCell className="tabular-nums">{scoredOn(model) ?? "—"}</TableCell>
                  <TableCell className="text-sm">{model ? modelScore(model) : "—"}</TableCell>
                  <TableCell className="hidden font-mono text-xs sm:table-cell">{goldenVersionOf(model) ?? "—"}</TableCell>
                </TableRow>
              ));
            })}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

function Parts({ types }: { types: readonly ModelTypeSummary[] }) {
  const rows = partRows(types);
  if (rows.length === 0) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Where each model is strong or weak</CardTitle>
        <CardDescription>The chosen version next to the newest run, for each kind of picture the set holds. Finder scores run from 0 to 1.</CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Test</TableHead>
              <TableHead>Part</TableHead>
              <TableHead>Pictures</TableHead>
              <TableHead>Chosen</TableHead>
              <TableHead>Newest run</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={`${row.task}-${row.part}`}>
                <TableCell>{modelLabel(row.task)}</TableCell>
                <TableCell>{row.part}</TableCell>
                <TableCell className="tabular-nums">{row.images ?? "—"}</TableCell>
                <TableCell className="tabular-nums">{row.chosen}</TableCell>
                <TableCell className="tabular-nums">{row.candidate}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

export function Golden() {
  const api = useApi();
  const [raw, setQuery] = useQueryState(GOLDEN_DEFAULTS);
  const page = Number.isInteger(Number(raw.page)) && Number(raw.page) >= 1 ? Number(raw.page) : 1;
  const filters = useMemo(() => toImageFilters({ queue: QUEUE, device: raw.device, rear: false, q: raw.q.trim() }), [raw.device, raw.q]);
  const offset = (page - 1) * PAGE_SIZE;

  const [listing, setListing] = useState<Listing | null>(null);
  const [gates, setGates] = useState<string[]>([]);
  const [types, setTypes] = useState<ModelTypeSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState(raw.q);
  const [target, setTarget] = useState(DEFAULT_TARGET);
  const [busy, setBusy] = useState(false);
  const changed = useRef(false);
  const request = useRef(0);

  const load = useCallback(async () => {
    const mine = ++request.current;
    setLoading(true);
    setError(null);
    try {
      const result = await retryOnce429(() => api.images({ ...filters, limit: PAGE_SIZE, offset }));
      if (mine === request.current) {
        // one link per picture: the thumbnail and the popup then share one download from the bucket
        const items = result.items.map((image) => ({ ...image, url: stableLink(image.id, image.url) ?? image.url }));
        setListing({ total: result.total, items });
      }
    } catch (e) {
      if (mine === request.current) setError(message(e));
    } finally {
      if (mine === request.current) setLoading(false);
    }
  }, [api, filters, offset]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    api.modelTypes().then((result) => setTypes(result.items), () => setTypes([]));
    api.imageCounts({ status: QUEUE }).then((counts) => setGates(counts.devices), () => setGates([]));
  }, [api]);

  useEffect(() => () => reviewTimer.abandon(), []);
  useEffect(() => setSearch(raw.q), [raw.q]);
  useEffect(() => {
    if (search === raw.q) return;
    const wait = setTimeout(() => setQuery({ q: search, page: "" }, { replace: true }), SEARCH_WAIT_MS);
    return () => clearTimeout(wait);
  }, [search, raw.q, setQuery]);

  const session = useReviewSession(() => {
    changed.current = true;
  });
  const items = listing?.items ?? [];
  const total = listing?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const close = () => {
    reviewTimer.abandon();
    setQuery({ open: "" }, { replace: true });
    if (changed.current) {
      changed.current = false;
      void load();
    }
  };

  const remove = async (image: ImageView) => {
    if (!window.confirm(GOLDEN_WARNING)) return;
    setError(null);
    try {
      await api.setGolden(image.id, false);
      setNotice(`${image.id} is out of the golden set.`);
      await load();
    } catch (e) {
      setError(message(e));
    }
  };

  const topUp = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.createGoldenSet(target);
      setNotice(
        result.added === 0
          ? "Nothing added: no more human-checked pictures to choose from."
          : `Added ${result.added} pictures. The golden set now has ${result.golden_total}.`,
      );
      await load();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">Golden set</h2>
        <p className="text-sm text-muted-foreground">
          The pictures every model is tested on. A model never trains on them. Change them with care: a new set means older scores no longer compare.
        </p>
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {notice && (
        <Alert>
          <AlertDescription>{notice}</AlertDescription>
        </Alert>
      )}

      <Scores types={types} />
      <Parts types={types} />

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Add pictures</CardTitle>
          <CardDescription>
            Fills the set up to the number below from human-checked pictures no run has seen. To pick one by hand, open it in{" "}
            <Link to="/check?side=pictures&queue=reviewed" className="underline underline-offset-4">Check</Link> and choose Add to golden set. Not possible once the digit and letter reader is chosen.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={topUp} className="flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1 text-xs text-muted-foreground">
              Pictures in the set
              <Input type="number" min={20} max={1000} className="h-9 w-32 text-sm" value={target} onChange={(event) => setTarget(Number(event.target.value))} />
            </label>
            <Button type="submit" disabled={busy || target < 20 || target > 1000}>
              {busy ? "Adding" : "Add pictures"}
            </Button>
          </form>
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-end gap-3">
        <Filter
          label="Gate"
          value={raw.device}
          onChange={(device) => setQuery({ device, page: "" })}
          options={[{ value: "", label: "All gates" }, ...gates.map((gate) => ({ value: gate, label: gate }))]}
        />
        <label className="flex flex-col gap-1 text-xs text-muted-foreground">
          Search
          <Input type="search" className="h-9 w-56 text-sm" placeholder="image id or plate" value={search} onChange={(event) => setSearch(event.target.value)} />
        </label>
        <Button type="button" variant="outline" onClick={() => void load()}>
          Refresh
        </Button>
      </div>

      {loading && items.length === 0 ? (
        <Skeleton className="h-64 w-full" />
      ) : items.length === 0 ? (
        <Card>
          <CardContent className="py-16 text-center text-muted-foreground">No pictures in the golden set.</CardContent>
        </Card>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Picture</TableHead>
              <TableHead className="hidden sm:table-cell">Time</TableHead>
              <TableHead className="hidden md:table-cell">Gate</TableHead>
              <TableHead>Plate</TableHead>
              <TableHead>Tests</TableHead>
              <TableHead className="hidden lg:table-cell">Boxes</TableHead>
              <TableHead>
                <span className="sr-only">Remove</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((image) => {
              const when = image.reviewed_at ?? image.captured_at;
              const open = () => setQuery({ open: image.id });
              return (
                <TableRow
                  key={image.id}
                  tabIndex={0}
                  data-testid="golden-row"
                  aria-label={`Open ${image.id}`}
                  className="cursor-pointer"
                  onClick={open}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && event.target === event.currentTarget) open();
                  }}
                >
                  <TableCell>
                    <BoxOverlay image={image} />
                  </TableCell>
                  <TableCell className="hidden whitespace-nowrap sm:table-cell">{when ? clock(when) : "–"}</TableCell>
                  <TableCell className="hidden md:table-cell">{image.device}</TableCell>
                  <TableCell className="font-mono">{image.plate_unreadable ? "unreadable" : (image.plate_text ?? "–")}</TableCell>
                  <TableCell>
                    <span className="flex flex-wrap gap-1">
                      {testedBy(image).map((task) => (
                        <Badge key={task} variant="secondary">{shortName(task)}</Badge>
                      ))}
                    </span>
                  </TableCell>
                  <TableCell className="hidden lg:table-cell">{boxSummary(image)}</TableCell>
                  <TableCell>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      aria-label={`Remove ${image.id} from the golden set`}
                      onClick={(event) => {
                        event.stopPropagation();
                        void remove(image);
                      }}
                    >
                      Remove
                    </Button>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      )}

      <div className="flex items-center justify-between text-sm text-muted-foreground">
        <span>{total} pictures in the golden set</span>
        <span className="flex items-center gap-2">
          <Button type="button" size="sm" variant="outline" disabled={page <= 1} onClick={() => setQuery({ page: String(page - 1) })}>
            Previous page
          </Button>
          <span>
            Page {page} of {pageCount}
          </span>
          <Button type="button" size="sm" variant="outline" disabled={page >= pageCount} onClick={() => setQuery({ page: String(page + 1) })}>
            Next page
          </Button>
        </span>
      </div>

      {raw.open !== "" && !loading && (
        <ReviewDialog
          openId={raw.open}
          items={items}
          base={offset}
          total={total}
          queue={QUEUE}
          filters={filters}
          session={session}
          onOpen={(id) => setQuery({ open: id }, { replace: true })}
          onClose={close}
        />
      )}
    </div>
  );
}
