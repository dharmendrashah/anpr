import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import type { BulkReviewResult, DeviceView, EventCounts, EventView, NotFrontKind, TrainingTally } from "../api/types.gen";
import type { Api } from "../api/client";
import { useApi } from "../ApiContext";
import { CaptureDialog } from "./CaptureView";
import { Filter } from "../components/Filter";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  CAPTURE_DEFAULTS,
  DECISION_LABEL,
  OUTCOME_LABEL,
  PAGE_SIZE,
  SORTS,
  SORT_LABEL,
  VIEWS,
  VIEW_LABEL,
  WINDOWS,
  BACKEND_LABEL,
  isBlind,
  backendShort,
  handoverShort,
  parseCaptureQuery,
  percent,
  plateOf,
  REASON_LABEL,
  reasonText,
  toEventQuery,
} from "../lib/captures";
import { BULK_KIND_TEXT } from "../lib/captureReview";
import { analyticsLink } from "../lib/analytics";
import { pages, stableLink } from "../lib/cache";
import { ago, clock } from "../lib/time";
import { toQueryString, useQueryState, wholeNumber } from "../lib/urlState";

const REFRESH_MS = 30000;

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

type Loaded = Awaited<ReturnType<Api["edgeEvents"]>>;
const REVALIDATE_MS = 30000; // a page seen this recently is shown as it is, not fetched again

const EMPTY_COUNTS: EventCounts = { all: 0, needs_look: 0, checked: 0, wrong: 0, audit: 0, audit_checked: 0, audit_wrong: 0 };

export function CaptureList({ fixedDevice }: { fixedDevice?: string }) {
  const api = useApi();
  const [raw, setQuery] = useQueryState(CAPTURE_DEFAULTS, { resetsPage: "page" });
  const values = parseCaptureQuery(raw);
  const page = wholeNumber(raw.page, 0);
  const device = fixedDevice ?? values.gate;

  const [items, setItems] = useState<EventView[]>([]);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState<EventCounts>(EMPTY_COUNTS);
  const [devices, setDevices] = useState<DeviceView[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [typed, setTyped] = useState(raw.q);
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const [tally, setTally] = useState<TrainingTally | null>(null);
  const [outcome, setOutcome] = useState<BulkReviewResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [reading, setReading] = useState<string | null>(null);

  useEffect(() => setTyped(raw.q), [raw.q]);
  useEffect(() => {
    api.trainingTally().then(setTally, () => undefined);
  }, [api, items]);
  useEffect(() => {
    api.edgeDevices().then((d) => setDevices(d.items), () => undefined);
  }, [api]);

  const queryKey = JSON.stringify([values, page, fixedDevice]);
  const load = useCallback(
    async (quiet: boolean) => {
      const seen = pages.get(queryKey) as Loaded | undefined;
      if (seen !== undefined && !quiet) {
        setItems(seen.items);
        setTotal(seen.total);
        setCounts(seen.counts);
        setLoading(false);
        if ((pages.age(queryKey) ?? Infinity) < REVALIDATE_MS) return;
      } else if (!quiet) setLoading(true);
      try {
        const fetched = await api.edgeEvents({ ...toEventQuery(values, fixedDevice), limit: PAGE_SIZE, offset: page * PAGE_SIZE });
        const result = { ...fetched, items: fetched.items.map((e) => ({ ...e, image_url: stableLink(e.id, e.image_url) })) };
        pages.set(queryKey, result);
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

  // a different page or filter is a different list: nothing stays ticked from the last one
  useEffect(() => {
    setPicked(new Set());
    setOutcome(null);
  }, [queryKey]);

  const toggle = (id: string) =>
    setPicked((now) => {
      const next = new Set(now);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  const allPicked = items.length > 0 && items.every((e) => picked.has(e.id));
  const bulk = async (action: "right" | "not_front", kind?: NotFrontKind) => {
    const [first, ...rest] = [...picked];
    if (first === undefined) return;
    setBusy(true);
    setError(null);
    try {
      setOutcome(await api.bulkReview(kind === undefined ? { ids: [first, ...rest], action } : { ids: [first, ...rest], action, not_front_kind: kind }));
      setPicked(new Set());
      pages.clear();
      await load(true);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const askToRead = async () => {
    setBusy(true);
    setError(null);
    setReading("Reading the plates...");
    try {
      const done = await api.proposePlates({ limit: 30 });
      setReading(`Read ${done.proposed}. ${done.failed > 0 ? `${done.failed} could not be read. ` : ""}${done.left} more waiting.`);
    } catch (e) {
      setReading(null);
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const cameras = [...new Set(devices.filter((d) => !device || d.id === device).flatMap((d) => Object.keys(d.camera_status)))].sort();
  const searchFor = (id: string) => toQueryString({ side: "gate", ...values, gate: device, page: String(page), open: id }, CAPTURE_DEFAULTS);
  const first = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const last = Math.min(total, page * PAGE_SIZE + items.length);
  // the popup keeps the page of the list that is behind it, and moving inside it replaces history
  const openId = raw.open;
  const setOpen = useCallback(
    (id: string) => setQuery({ open: id, page: raw.page }, { replace: openId !== "" && id !== "" }),
    [setQuery, raw.page, openId],
  );
  const closePopup = useCallback(() => {
    setOpen("");
    pages.clear();
    void load(true);
  }, [setOpen, load]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3">
        <div role="group" aria-label="View" className="flex flex-wrap gap-2">
          {VIEWS.map((view) => (
            <Button key={view} type="button" size="sm" variant={values.view === view ? "default" : "outline"} aria-pressed={values.view === view} onClick={() => setQuery(view === "audit" ? { view, sort: "random", seed: "audit" } : { view })}>
              {VIEW_LABEL[view]}
              <span className="ml-1 tabular-nums opacity-70">{view === "needs-look" ? counts.needs_look : view === "all" ? counts.all : view === "checked" ? counts.checked : view === "audit" ? counts.audit : counts.wrong}</span>
            </Button>
          ))}
        </div>
        <div className="flex flex-1 flex-wrap items-end gap-3 md:justify-end">
          <Link
            to={analyticsLink({ gate: device, camera: values.camera, version: values.version, release: values.release, from: values.from, to: values.to })}
            className="pb-2 text-sm underline underline-offset-2 focus-visible:outline-2"
          >
            {fixedDevice ? "See analytics for this gate" : "Analytics"}
          </Link>
          {!fixedDevice && (
            <Filter label="Gate" value={values.gate} onChange={(gate) => setQuery({ gate })} options={[{ value: "", label: "All gates" }, ...devices.map((d) => ({ value: d.id, label: d.name || d.gate }))]} />
          )}
          <Filter label="Camera" value={values.camera} onChange={(camera) => setQuery({ camera })} options={[{ value: "", label: "All cameras" }, ...cameras.map((c) => ({ value: c, label: c }))]} />
          <Filter label="Result" value={values.decision} onChange={(decision) => setQuery({ decision })} options={[{ value: "", label: "Any" }, ...(["read", "held", "no_plate", "not_read"] as const).map((d) => ({ value: d, label: DECISION_LABEL[d] }))]} />
          <Filter label="Backend" value={values.backend} onChange={(backend) => setQuery({ backend })} options={[{ value: "", label: "Any" }, ...Object.entries(BACKEND_LABEL).map(([value, label]) => ({ value, label }))]} />
          <Filter label="Why look" value={values.reason} onChange={(reason) => setQuery({ reason })} options={[{ value: "", label: "Any" }, ...Object.entries(REASON_LABEL).map(([value, label]) => ({ value, label }))]} />
          <Filter label="Close enough?" value={values.near} onChange={(near) => setQuery({ near })} options={[{ value: "", label: "Any" }, { value: "unanswered", label: "Not answered" }]} />
          <Filter label="Exam" value={values.exam} onChange={(exam) => setQuery({ exam })} options={[{ value: "", label: "All captures" }, { value: "1", label: "Exam only" }]} />
          <Filter label="Same truck" value={values.twins} onChange={(twins) => setQuery({ twins })} options={[{ value: "", label: "Both cameras" }, { value: "hide", label: "First camera only" }]} />
          <Filter
            label="Time"
            value={values.from ? "dates" : values.hours}
            onChange={(hours) => setQuery({ hours, from: "", to: "" })}
            options={[...(values.from ? [{ value: "dates", label: values.to && values.to !== values.from ? `${values.from} to ${values.to}` : values.from }] : []), ...WINDOWS.map((w) => ({ value: w.hours, label: w.label }))]}
          />
          <Filter label="Order" value={values.sort} onChange={(sort) => setQuery({ sort })} options={SORTS.map((s) => ({ value: s, label: SORT_LABEL[s] }))} />
          <div className="flex flex-col gap-1">
            <label htmlFor="plate-search" className="text-xs text-muted-foreground">
              Plate
            </label>
            <Input id="plate-search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="1871" className="h-9 w-28" />
          </div>
        </div>
      </div>

      {(values.version || values.release) && (
        <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground" data-testid="narrowed">
          <span>
            Only {[values.version && `camera version ${values.version === "none" ? "unknown" : values.version}`, values.release && `release ${values.release === "none" ? "unknown" : values.release}`].filter(Boolean).join(", ")}.
          </span>
          <Button type="button" size="sm" variant="ghost" onClick={() => setQuery({ version: "", release: "" })}>
            Clear
          </Button>
        </p>
      )}

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {tally && (
        <p className="text-sm text-muted-foreground" data-testid="training-tally">
          Checks of gate captures today: <span className="tabular-nums text-foreground">{tally.added_today}</span>. Waiting for the next training run: <span className="tabular-nums text-foreground">{tally.waiting}</span>.
          {" "}
          Not-front pictures ready for the front finder: <span className="tabular-nums text-foreground">{tally.front_negatives}</span> of {tally.front_negatives_needed}. Set aside for the exam: <span className="tabular-nums text-foreground">{tally.exam_images}</span>.
        </p>
      )}

      <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
        <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void askToRead()}>
          Ask Gemini to read 30 more
        </Button>
        <span data-testid="reading-status">{reading ?? "A suggestion helps you type. Only what you save counts."}</span>
      </p>

      {picked.size > 0 && (
        <div role="group" aria-label="Selected captures" className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/40 p-2 text-sm">
          <span className="tabular-nums">{picked.size} selected</span>
          <Button type="button" size="sm" disabled={busy} onClick={() => void bulk("right")}>
            Read is right (not close or far)
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void bulk("not_front")}>
            Not a front
          </Button>
          {(["rear", "side", "no_vehicle"] as const).map((kind) => (
            <Button key={kind} type="button" size="sm" variant="outline" disabled={busy} onClick={() => void bulk("not_front", kind)}>
              {BULK_KIND_TEXT[kind]}
            </Button>
          ))}
          <Button type="button" size="sm" variant="ghost" disabled={busy} onClick={() => setPicked(new Set())}>
            Clear
          </Button>
        </div>
      )}
      {outcome && (
        <div role="status" className="text-sm">
          <p>
            Checked {outcome.done}
            {outcome.skipped.length > 0 && `, skipped ${outcome.skipped.length}`}.
          </p>
          {outcome.skipped.length > 0 && (
            <ul className="list-disc pl-5 text-muted-foreground">
              {outcome.skipped.slice(0, 5).map((skip) => (
                <li key={skip.id}>
                  <span className="font-mono">{skip.id}</span>: {skip.reason}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-8">
                <input type="checkbox" aria-label="Select all on this page" checked={allPicked} onChange={() => setPicked(allPicked ? new Set() : new Set(items.map((e) => e.id)))} />
              </TableHead>
              <TableHead className="w-24">Picture</TableHead>
              <TableHead>Read</TableHead>
              <TableHead>Why it is here</TableHead>
              <TableHead className="hidden md:table-cell">Gate</TableHead>
              <TableHead className="hidden lg:table-cell">Backend</TableHead>
              <TableHead className="hidden xl:table-cell">Controller</TableHead>
              <TableHead className="text-right">When</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading
              ? Array.from({ length: 6 }, (_, i) => (
                  <TableRow key={i}>
                    <TableCell colSpan={7}>
                      <Skeleton className="h-10 w-full" />
                    </TableCell>
                  </TableRow>
                ))
              : items.map((event) => <Row key={event.id} event={event} blind={isBlind(values.view, event)} onOpen={setOpen} searchFor={searchFor} picked={picked.has(event.id)} onToggle={toggle} />)}
            {!loading && items.length === 0 && (
              <TableRow>
                <TableCell colSpan={7} className="py-10 text-center text-sm text-muted-foreground">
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
      <CaptureDialog openId={openId} onOpen={setOpen} onClose={closePopup} />
    </div>
  );
}

function Empty({ view }: { view: string }) {
  if (view === "needs-look") return <>Nothing needs a look. The gates are reading well.</>;
  if (view === "checked") return <>Nothing has been checked in this time. Open a capture from Needs a look to check it.</>;
  if (view === "audit") return <>No accepted trucks with a stored picture in this time.</>;
  if (view === "wrong") return <>Nothing has been corrected in this time.</>;
  return <>No captures match. Widen the time, or check that the gates are online.</>;
}

function Row({ event, blind, onOpen, searchFor, picked, onToggle }: { event: EventView; blind: boolean; onOpen: (id: string) => void; searchFor: (id: string) => string; picked: boolean; onToggle: (id: string) => void }) {
  const plate = blind ? null : plateOf(event);
  return (
    <TableRow className="cursor-pointer" onClick={() => onOpen(event.id)}>
      <TableCell onClick={(e) => e.stopPropagation()}>
        <input type="checkbox" aria-label={`Select ${plate ?? "capture"}`} checked={picked} onChange={() => onToggle(event.id)} />
      </TableCell>
      <TableCell>
        {event.image_url ? (
          <img src={event.image_url} alt="" loading="lazy" className="h-10 w-[4.5rem] rounded object-cover" />
        ) : (
          <div className="flex h-10 w-[4.5rem] items-center justify-center rounded bg-muted text-[10px] text-muted-foreground">no picture</div>
        )}
      </TableCell>
      <TableCell>
        {blind ? (
          <span className="text-base text-muted-foreground">Type this plate</span>
        ) : (
          <Link to={searchFor(event.id) || "?"} onClick={(e) => e.stopPropagation()} className="font-mono text-base font-semibold hover:underline focus-visible:outline-2">
            {plate ?? "No plate"}
          </Link>
        )}
        {!blind && event.ocr_confidence !== null && <span className="ml-2 text-xs text-muted-foreground">{percent(event.ocr_confidence)} sure</span>}
        {event.settings_version !== null && <span className="ml-2 text-xs text-muted-foreground">camera v{event.settings_version}</span>}
      </TableCell>
      <TableCell>
        {blind ? <span className="text-sm text-muted-foreground">To check, blind</span> : <Why event={event} />}
        {event.twin_of && <div className="mt-1 text-xs text-muted-foreground">Same truck as the other camera saw</div>}
      </TableCell>
      <TableCell className="hidden md:table-cell">
        <div>{event.gate}</div>
        <div className="text-xs text-muted-foreground">{event.camera_id}</div>
      </TableCell>
      <TableCell className="hidden lg:table-cell text-sm">{blind ? "" : backendShort(event.verification)}</TableCell>
      <TableCell className="hidden xl:table-cell text-sm">{blind ? "" : handoverShort(event.handover)}</TableCell>
      <TableCell className="text-right text-sm tabular-nums" title={clock(event.captured_at)}>
        {ago(event.captured_at)}
        <Link to={`/captures/${encodeURIComponent(event.id)}/video`} onClick={(e) => e.stopPropagation()} className="block text-xs underline">
          Watch video
        </Link>
      </TableCell>
    </TableRow>
  );
}

function Why({ event }: { event: EventView }) {
  if (event.review) {
    const typed = event.review.plate && event.review.outcome === "corrected" ? ` to ${event.review.plate}` : "";
    const unanswered = event.review.outcome !== "not_front" && event.review.near_enough === null;
    return (
      <div className="flex flex-wrap items-center gap-1">
        <Badge variant="secondary">{`${OUTCOME_LABEL[event.review.outcome] ?? event.review.outcome}${typed}`}</Badge>
        {unanswered && <Badge variant="outline">Close or far?</Badge>}
      </div>
    );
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
