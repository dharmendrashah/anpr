import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import type { CheckItem, DeviceView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Filter } from "../components/Filter";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ReviewDialog } from "../components/ReviewDialog";
import type { PopupNav } from "../components/PopupNav";
import { CaptureDialog } from "./CaptureView";
import { PAGE_SIZE, OUTCOME_LABEL, VIEWS, VIEW_LABEL, WINDOWS, reasonText } from "../lib/captures";
import { checkLink } from "../lib/check";
import { REVIEW_DEFAULTS, parseReviewQuery, toImageFilters } from "../lib/review";
import { reviewTimer } from "../lib/reviewTimer";
import { useReviewSession } from "../lib/useReviewSession";
import { ago, clock } from "../lib/time";
import { toQueryString, useQueryState, wholeNumber } from "../lib/urlState";

const REFRESH_MS = 30000;
export const CHECK_ALL_DEFAULTS = { view: "needs-look", gate: "", q: "", hours: "", from: "", to: "", sort: "newest", page: "0", open: "", picture: "", queue: "" };
const NO_COUNTS = { all: 0, needs_look: 0, checked: 0, wrong: 0, audit: 0 };
const COUNT_OF = { "needs-look": "needs_look", all: "all", checked: "checked", wrong: "wrong", audit: "audit" } as const;

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

/** Gate captures and older pictures in one list, newest first. A gate capture opens here; a picture opens in its own list. */
export function CheckAll() {
  const api = useApi();
  const [raw, setQuery] = useQueryState(CHECK_ALL_DEFAULTS, { resetsPage: "page" });
  const page = wholeNumber(raw.page, 0);
  const [items, setItems] = useState<CheckItem[]>([]);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState(NO_COUNTS);
  const [devices, setDevices] = useState<DeviceView[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [typed, setTyped] = useState(raw.q);

  useEffect(() => setTyped(raw.q), [raw.q]);
  useEffect(() => {
    api.edgeDevices().then(
      (d) => setDevices(d.items),
      () => undefined,
    );
  }, [api]);

  const key = JSON.stringify([raw.view, raw.gate, raw.q, raw.hours, raw.from, raw.to, raw.sort, page]);
  const load = useCallback(
    async (quiet: boolean) => {
      if (!quiet) setLoading(true);
      try {
        const fetched = await api.check({
          view: raw.view,
          ...(raw.gate ? { device: raw.gate } : {}),
          ...(raw.q ? { q: raw.q } : {}),
          ...(raw.from
            ? { from: raw.from, ...(raw.to ? { to: raw.to } : {}) }
            : wholeNumber(raw.hours, 0, 1)
              ? { hours: wholeNumber(raw.hours, 0, 1) }
              : {}),
          sort: raw.sort === "oldest" ? "oldest" : "newest",
          limit: PAGE_SIZE,
          offset: page * PAGE_SIZE,
        });
        setItems(fetched.items);
        setTotal(fetched.total);
        setCounts(fetched.counts);
        setError(null);
      } catch (e) {
        setError(message(e));
      } finally {
        setLoading(false);
      }
    },
    // the key stands for every filter: the list reloads exactly when one changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [api, key],
  );
  useEffect(() => {
    void load(false);
    const timer = setInterval(() => void load(true), REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  useEffect(() => {
    if (typed === raw.q) return;
    const timer = setTimeout(() => setQuery({ q: typed }, { replace: true }), 350);
    return () => clearTimeout(timer);
  }, [typed, raw.q, setQuery]);

  const first = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const last = Math.min(total, page * PAGE_SIZE + items.length);
  const pictureQueue = parseReviewQuery({ ...REVIEW_DEFAULTS, queue: raw.queue }).queue;
  const view = VIEWS.find((one) => one === raw.view) ?? "needs-look";
  const closePopup = useCallback(() => {
    setQuery({ open: "" }, { replace: true });
    void load(true);
  }, [setQuery, load]);
  const session = useReviewSession(() => undefined);
  const closePicture = () => {
    reviewTimer.abandon(); // the time spent on the last picture is not a sample
    setQuery({ picture: "", queue: "" }, { replace: true });
    void load(true);
  };

  // Both kinds of popup walk this page's rows, in the order shown. The rows are kept as they were
  // when the popup opened, so a saved row that leaves the view does not move the others.
  const popupOpen = raw.open !== "" || raw.picture !== "";
  const [frozen, setFrozen] = useState<CheckItem[] | null>(null);
  useEffect(() => {
    if (!popupOpen) setFrozen(null);
    else if (frozen === null && !loading && items.length > 0) setFrozen(items);
  }, [popupOpen, frozen, loading, items]);
  const at = frozen === null ? -1 : frozen.findIndex((one) => one.id === (raw.open !== "" ? raw.open : raw.picture) && (one.kind === "picture") === (raw.open === ""));
  const nav: PopupNav | undefined =
    frozen === null || at < 0
      ? undefined
      : {
          previousId: frozen[at - 1]?.id ?? null,
          nextId: frozen[at + 1]?.id ?? null,
          position: `${page * PAGE_SIZE + at + 1} of ${total}`,
        };
  const moveTo = (id: string) => {
    const row = frozen?.find((one) => one.id === id);
    if (row) setQuery(openingFields(row), { replace: true });
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3">
        <div role="group" aria-label="View" className="flex flex-wrap gap-2">
          {VIEWS.map((one) => (
            <Button
              key={one}
              type="button"
              size="sm"
              variant={view === one ? "default" : "outline"}
              aria-pressed={view === one}
              onClick={() => setQuery({ view: one })}
            >
              {VIEW_LABEL[one]}
              <span className="ml-1 tabular-nums opacity-70">{counts[COUNT_OF[one]]}</span>
            </Button>
          ))}
        </div>
        <div className="flex flex-1 flex-wrap items-end gap-3 md:justify-end">
          <Filter
            label="Gate"
            value={raw.gate}
            onChange={(gate) => setQuery({ gate })}
            options={[{ value: "", label: "All gates" }, ...devices.map((d) => ({ value: d.id, label: d.name || d.gate }))]}
          />
          <Filter
            label="Time"
            value={raw.from ? "dates" : raw.hours}
            onChange={(hours) => setQuery({ hours, from: "", to: "" })}
            options={[
              { value: "", label: "Any time (gate captures: 7 days)" },
              ...(raw.from ? [{ value: "dates", label: raw.to && raw.to !== raw.from ? `${raw.from} to ${raw.to}` : raw.from }] : []),
              ...WINDOWS.map((w) => ({ value: w.hours, label: w.label })),
            ]}
          />
          <Filter
            label="Order"
            value={raw.sort}
            onChange={(sort) => setQuery({ sort })}
            options={[
              { value: "newest", label: "Newest first" },
              { value: "oldest", label: "Oldest first" },
            ]}
          />
          <div className="flex flex-col gap-1">
            <label htmlFor="check-search" className="text-xs text-muted-foreground">
              Plate
            </label>
            <Input id="check-search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="1871" className="h-9 w-28" />
          </div>
        </div>
      </div>
      <p className="text-sm text-muted-foreground">
        The tools for one kind are in{" "}
        <Link to={checkLink("gate", { view: "needs-look" })} className="underline underline-offset-2">
          From the gate
        </Link>{" "}
        and{" "}
        <Link to={checkLink("pictures")} className="underline underline-offset-2">
          Older pictures
        </Link>
        .
      </p>

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-24">Picture</TableHead>
              <TableHead>Plate</TableHead>
              <TableHead>State</TableHead>
              <TableHead className="hidden md:table-cell">From</TableHead>
              <TableHead className="text-right">When</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading
              ? Array.from({ length: 6 }, (_, i) => (
                  <TableRow key={i}>
                    <TableCell colSpan={5}>
                      <Skeleton className="h-10 w-full" />
                    </TableCell>
                  </TableRow>
                ))
              : items.map((item) => (
                  <Row
                    key={`${item.kind}:${item.id}`}
                    item={item}
                    searchFor={(one) => toQueryString({ ...raw, page: String(page), ...openingFields(one) }, CHECK_ALL_DEFAULTS)}
                    onOpen={(one) => setQuery(openingFields(one))}
                  />
                ))}
            {!loading && items.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="py-10 text-center text-sm text-muted-foreground">
                  Nothing matches. Widen the time, or pick another view.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>

      <div className="flex items-center justify-between text-sm text-muted-foreground">
        <span className="tabular-nums">{total === 0 ? "Nothing to show" : `${first} to ${last} of ${total}`}</span>
        <div className="flex gap-2">
          <Button type="button" size="sm" variant="outline" disabled={page === 0} onClick={() => setQuery({ page: String(page - 1) })}>
            Previous
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={last >= total} onClick={() => setQuery({ page: String(page + 1) })}>
            Next
          </Button>
        </div>
      </div>
      <CaptureDialog
        openId={raw.open}
        nav={nav}
        onOpen={(id) => (nav ? moveTo(id) : setQuery({ open: id }, { replace: true }))}
        onClose={closePopup}
      />
      {raw.picture !== "" && (
        <ReviewDialog
          openId={raw.picture}
          items={[]}
          base={0}
          total={0}
          queue={pictureQueue}
          filters={toImageFilters({ queue: pictureQueue, device: "", rear: false, q: "" })}
          session={session}
          nav={nav}
          onOpen={(id) => (nav ? moveTo(id) : setQuery({ picture: id }, { replace: true }))}
          onClose={closePicture}
        />
      )}
    </div>
  );
}

function stateOf(item: CheckItem) {
  if (item.state === "rejected") return <Badge variant="secondary">Rejected</Badge>;
  if (item.blind && item.state === "needs_look") return <span className="text-sm text-muted-foreground">To check, blind</span>;
  if (item.event?.review) {
    const review = item.event.review;
    const typed = review.plate && review.outcome === "corrected" ? ` to ${review.plate}` : "";
    return <Badge variant="secondary">{`${OUTCOME_LABEL[review.outcome] ?? review.outcome}${typed}`}</Badge>;
  }
  if (item.state === "checked") return <Badge variant="secondary">Checked</Badge>;
  if (item.state === "corrected") return <Badge variant="secondary">Corrected</Badge>;
  if (item.backend_confirmed && item.reasons.length === 0) {
    return (
      <div>
        <div className="text-sm">Confirmed by the backend</div>
        <div className="text-xs text-muted-foreground">Used for training as it is.</div>
      </div>
    );
  }
  if (item.reasons.length === 0) return <span className="text-sm text-muted-foreground">Needs a look</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {item.reasons.map((reason) => (
        <Badge key={reason} variant="outline">
          {reasonText(reason)}
        </Badge>
      ))}
    </div>
  );
}

/** The address fields that open one row's popup over this list: a gate capture by `open`, an older picture by `picture` and its queue. */
function openingFields(item: CheckItem): Record<string, string> {
  return item.kind === "picture" ? { open: "", picture: item.id, queue: item.queue ?? "proposed" } : { open: item.id, picture: "", queue: "" };
}

function Row({ item, searchFor, onOpen }: { item: CheckItem; searchFor: (item: CheckItem) => string; onOpen: (item: CheckItem) => void }) {
  const picture = item.kind === "picture";
  const target = searchFor(item) || "?";
  return (
    <TableRow className="cursor-pointer" onClick={() => onOpen(item)}>
      <TableCell>
        {item.image_url ? (
          <img src={item.image_url} alt="" loading="lazy" className="h-10 w-[4.5rem] rounded object-cover" />
        ) : (
          <div className="flex h-10 w-[4.5rem] items-center justify-center rounded bg-muted text-[10px] text-muted-foreground">
            no picture
          </div>
        )}
      </TableCell>
      <TableCell>
        {item.blind ? (
          <span className="text-base text-muted-foreground">Type this plate</span>
        ) : (
          <>
            <Link
              to={target}
              onClick={(e) => e.stopPropagation()}
              className="font-mono text-base font-semibold hover:underline focus-visible:outline-2"
            >
              {item.plate ?? "No plate"}
            </Link>
            {item.plate !== null && item.state === "needs_look" && !item.backend_confirmed && <div className="text-xs text-muted-foreground">read by the gate, not checked</div>}
          </>
        )}
      </TableCell>
      <TableCell>{stateOf(item)}</TableCell>
      <TableCell className="hidden md:table-cell">
        <div>{picture ? "Picture only" : (item.event?.gate ?? "Gate capture")}</div>
        <div className="text-xs text-muted-foreground">{picture ? item.device : (item.event?.camera_id ?? item.device)}</div>
      </TableCell>
      <TableCell className="text-right text-sm tabular-nums" title={item.at ? clock(item.at) : undefined}>
        {ago(item.at)}
      </TableCell>
    </TableRow>
  );
}
