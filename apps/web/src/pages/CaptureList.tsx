import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import type { DeviceView, EventCounts, EventView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Filter } from "../components/Filter";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  BACKENDS,
  CAPTURE_DEFAULTS,
  DECISIONS,
  DECISION_LABEL,
  OUTCOME_LABEL,
  PAGE_SIZE,
  SORTS,
  SORT_LABEL,
  VIEWS,
  VIEW_LABEL,
  WINDOWS,
  BACKEND_LABEL,
  backendShort,
  percent,
  plateOf,
  reasonText,
  toEventQuery,
} from "../lib/captures";
import { ago, clock } from "../lib/time";
import { oneOf, toQueryString, useQueryState, wholeNumber } from "../lib/urlState";

const REFRESH_MS = 30000;

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

const EMPTY_COUNTS: EventCounts = { all: 0, needs_look: 0, checked: 0, wrong: 0 };

export function CaptureList({ fixedDevice }: { fixedDevice?: string }) {
  const api = useApi();
  const navigate = useNavigate();
  const { search } = useLocation();
  const [raw, setQuery] = useQueryState(CAPTURE_DEFAULTS, { resetsPage: "page" });
  const values = {
    ...raw,
    view: oneOf(raw.view, VIEWS, "needs-look"),
    decision: oneOf(raw.decision, DECISIONS, ""),
    backend: oneOf(raw.backend, BACKENDS, ""),
    sort: oneOf(raw.sort, SORTS, "newest"),
    hours: oneOf(raw.hours, WINDOWS.map((w) => w.hours), "168"),
  };
  const page = wholeNumber(raw.page, 0);
  const device = fixedDevice ?? values.gate;

  const [items, setItems] = useState<EventView[]>([]);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState<EventCounts>(EMPTY_COUNTS);
  const [devices, setDevices] = useState<DeviceView[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [typed, setTyped] = useState(raw.q);

  useEffect(() => setTyped(raw.q), [raw.q]);
  useEffect(() => {
    api.edgeDevices().then((d) => setDevices(d.items), () => undefined);
  }, [api]);

  const queryKey = JSON.stringify([values, page, fixedDevice]);
  const load = useCallback(
    async (quiet: boolean) => {
      if (!quiet) setLoading(true);
      try {
        const result = await api.edgeEvents({ ...toEventQuery(values, fixedDevice), limit: PAGE_SIZE, offset: page * PAGE_SIZE });
        setItems(result.items);
        setTotal(result.total);
        setCounts(result.counts);
        setError(null);
      } catch (e) {
        setError(message(e));
      } finally {
        setLoading(false);
      }
    },
    // the key stands for every filter: the list reloads exactly when one changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [api, queryKey],
  );

  useEffect(() => {
    void load(false);
    const timer = setInterval(() => void load(true), REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  // typing in the search box updates the address a moment later, replacing history entries
  useEffect(() => {
    if (typed === raw.q) return;
    const timer = setTimeout(() => setQuery({ q: typed }, { replace: true }), 350);
    return () => clearTimeout(timer);
  }, [typed, raw.q, setQuery]);

  const cameras = [...new Set(devices.filter((d) => !device || d.id === device).flatMap((d) => Object.keys(d.camera_status)))].sort();
  const linkSearch = toQueryString({ ...values, gate: device, page: String(page) }, CAPTURE_DEFAULTS);
  const first = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const last = Math.min(total, page * PAGE_SIZE + items.length);
  const open = (id: string) => navigate(`/captures/${encodeURIComponent(id)}${linkSearch}`);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3">
        <div role="group" aria-label="View" className="flex flex-wrap gap-2">
          {VIEWS.map((view) => (
            <Button key={view} type="button" size="sm" variant={values.view === view ? "default" : "outline"} aria-pressed={values.view === view} onClick={() => setQuery({ view })}>
              {VIEW_LABEL[view]}
              <span className="ml-1 tabular-nums opacity-70">{view === "needs-look" ? counts.needs_look : view === "all" ? counts.all : view === "checked" ? counts.checked : counts.wrong}</span>
            </Button>
          ))}
        </div>
        <div className="flex flex-1 flex-wrap items-end gap-3 md:justify-end">
          {!fixedDevice && (
            <Filter label="Gate" value={values.gate} onChange={(gate) => setQuery({ gate })} options={[{ value: "", label: "All gates" }, ...devices.map((d) => ({ value: d.id, label: d.name || d.gate }))]} />
          )}
          <Filter label="Camera" value={values.camera} onChange={(camera) => setQuery({ camera })} options={[{ value: "", label: "All cameras" }, ...cameras.map((c) => ({ value: c, label: c }))]} />
          <Filter label="Result" value={values.decision} onChange={(decision) => setQuery({ decision })} options={[{ value: "", label: "Any" }, ...(["read", "held", "no_plate"] as const).map((d) => ({ value: d, label: DECISION_LABEL[d] }))]} />
          <Filter label="Backend" value={values.backend} onChange={(backend) => setQuery({ backend })} options={[{ value: "", label: "Any" }, ...Object.entries(BACKEND_LABEL).map(([value, label]) => ({ value, label }))]} />
          <Filter label="Time" value={values.hours} onChange={(hours) => setQuery({ hours })} options={WINDOWS.map((w) => ({ value: w.hours, label: w.label }))} />
          <Filter label="Order" value={values.sort} onChange={(sort) => setQuery({ sort })} options={SORTS.map((s) => ({ value: s, label: SORT_LABEL[s] }))} />
          <div className="flex flex-col gap-1">
            <label htmlFor="plate-search" className="text-xs text-muted-foreground">
              Plate
            </label>
            <Input id="plate-search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="1871" className="h-9 w-28" />
          </div>
        </div>
      </div>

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
              <TableHead>Read</TableHead>
              <TableHead>Why it is here</TableHead>
              <TableHead className="hidden md:table-cell">Gate</TableHead>
              <TableHead className="hidden lg:table-cell">Backend</TableHead>
              <TableHead className="text-right">When</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading
              ? Array.from({ length: 6 }, (_, i) => (
                  <TableRow key={i}>
                    <TableCell colSpan={6}>
                      <Skeleton className="h-10 w-full" />
                    </TableCell>
                  </TableRow>
                ))
              : items.map((event) => <Row key={event.id} event={event} onOpen={open} linkSearch={linkSearch} />)}
            {!loading && items.length === 0 && (
              <TableRow>
                <TableCell colSpan={6} className="py-10 text-center text-sm text-muted-foreground">
                  <Empty view={values.view} />
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>

      <div className="flex items-center justify-between text-sm text-muted-foreground">
        <span className="tabular-nums">{total === 0 ? "No captures" : `${first} to ${last} of ${total}`}</span>
        <div className="flex gap-2">
          <Button type="button" size="sm" variant="outline" disabled={page === 0} onClick={() => setQuery({ page: String(page - 1) })}>
            Previous
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={last >= total} onClick={() => setQuery({ page: String(page + 1) })}>
            Next
          </Button>
        </div>
      </div>
    </div>
  );
}

function Empty({ view }: { view: string }) {
  if (view === "needs-look") return <>Nothing needs a look. The gates are reading well.</>;
  if (view === "checked") return <>Nothing has been checked in this time. Open a capture from Needs a look to check it.</>;
  if (view === "wrong") return <>Nothing has been corrected in this time.</>;
  return <>No captures match. Widen the time, or check that the gates are online.</>;
}

function Row({ event, onOpen, linkSearch }: { event: EventView; onOpen: (id: string) => void; linkSearch: string }) {
  const plate = plateOf(event);
  return (
    <TableRow className="cursor-pointer" onClick={() => onOpen(event.id)}>
      <TableCell>
        {event.image_url ? (
          <img src={event.image_url} alt="" loading="lazy" className="h-10 w-[4.5rem] rounded object-cover" />
        ) : (
          <div className="flex h-10 w-[4.5rem] items-center justify-center rounded bg-muted text-[10px] text-muted-foreground">no picture</div>
        )}
      </TableCell>
      <TableCell>
        <Link to={`/captures/${encodeURIComponent(event.id)}${linkSearch}`} onClick={(e) => e.stopPropagation()} className="font-mono text-base font-semibold hover:underline focus-visible:outline-2">
          {plate ?? "No plate"}
        </Link>
        {event.ocr_confidence !== null && <span className="ml-2 text-xs text-muted-foreground">{percent(event.ocr_confidence)} sure</span>}
      </TableCell>
      <TableCell>
        <Why event={event} />
      </TableCell>
      <TableCell className="hidden md:table-cell">
        <div>{event.gate}</div>
        <div className="text-xs text-muted-foreground">{event.camera_id}</div>
      </TableCell>
      <TableCell className="hidden lg:table-cell text-sm">{backendShort(event.verification)}</TableCell>
      <TableCell className="text-right text-sm tabular-nums" title={clock(event.captured_at)}>
        {ago(event.captured_at)}
      </TableCell>
    </TableRow>
  );
}

function Why({ event }: { event: EventView }) {
  if (event.review) {
    const typed = event.review.plate && event.review.outcome === "corrected" ? ` to ${event.review.plate}` : "";
    return <Badge variant="secondary">{`${OUTCOME_LABEL[event.review.outcome] ?? event.review.outcome}${typed}`}</Badge>;
  }
  if (event.reasons.length === 0) return <span className="text-sm text-muted-foreground">Looks fine</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {event.reasons.map((reason) => (
        <Badge key={reason} variant="outline">
          {reasonText(reason)}
        </Badge>
      ))}
    </div>
  );
}
