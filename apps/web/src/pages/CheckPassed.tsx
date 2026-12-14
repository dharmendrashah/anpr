import { useCallback, useEffect, useMemo, useState } from "react";
import type { CheckItem, DeviceView, PassedSummary, PassedSteps } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Filter } from "../components/Filter";
import type { PopupNav } from "../components/PopupNav";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { handoverShort, PAGE_SIZE, WINDOWS } from "../lib/captures";
import { formatMs } from "../lib/edge";
import { PASSED_DEFAULTS, isSlow, matchedOn, periodText, toListQuery, toPassedQuery, type Versions } from "../lib/passed";
import { ago, clock } from "../lib/time";
import { useQueryState, wholeNumber } from "../lib/urlState";
import { CaptureDialog } from "./CaptureView";
import { PassedTotals } from "./PassedTotals";

const REFRESH_MS = 30000;
const COLUMNS = 10;

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

/** Captures the backend found a vehicle for: totals over the whole period above, then one row per capture with its step times. */
export function CheckPassed() {
  const api = useApi();
  const [raw, setQuery] = useQueryState(PASSED_DEFAULTS, { resetsPage: "page" });
  const page = wholeNumber(raw.page, 0);
  const [items, setItems] = useState<CheckItem[]>([]);
  const [total, setTotal] = useState(0);
  const [summary, setSummary] = useState<PassedSummary | null>(null);
  const [asOf, setAsOf] = useState<string | null>(null);
  const [devices, setDevices] = useState<DeviceView[]>([]);
  const [versions, setVersions] = useState<Versions>(new Map());
  const [error, setError] = useState<string | null>(null);
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [typed, setTyped] = useState(raw.q);

  useEffect(() => setTyped(raw.q), [raw.q]);
  useEffect(() => {
    api.edgeDevices().then(
      (d) => setDevices(d.items),
      () => undefined,
    );
    api.models().then(
      (m) => setVersions(new Map(m.items.map((one) => [one.id, one.version]))),
      () => undefined,
    );
  }, [api]);

  const filters = JSON.stringify([raw.gate, raw.q, raw.hours, raw.from, raw.to]);
  const key = JSON.stringify([filters, page]);
  const load = useCallback(
    async (quiet: boolean) => {
      if (!quiet) setLoading(true);
      try {
        const fetched = await api.check(toListQuery(raw, page));
        setItems(fetched.items);
        setTotal(fetched.total);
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

  // the totals scan every capture of the period, so they load when a filter changes and not on the timer
  useEffect(() => {
    let live = true;
    setSummary(null);
    api.edgePassed(toPassedQuery(raw)).then(
      (got) => {
        if (!live) return;
        setSummary(got);
        setAsOf(new Date().toISOString());
        setSummaryError(null);
      },
      (e: unknown) => live && setSummaryError(message(e)),
    );
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, filters]);

  useEffect(() => {
    if (typed === raw.q) return;
    const timer = setTimeout(() => setQuery({ q: typed }, { replace: true }), 350);
    return () => clearTimeout(timer);
  }, [typed, raw.q, setQuery]);

  // The popup walks this page's rows as they were when it opened, so a refresh does not move them.
  const [frozen, setFrozen] = useState<CheckItem[] | null>(null);
  useEffect(() => {
    if (raw.open === "") setFrozen(null);
    else if (frozen === null && !loading && items.length > 0) setFrozen(items);
  }, [raw.open, frozen, loading, items]);
  const at = frozen === null ? -1 : frozen.findIndex((one) => one.id === raw.open);
  const nav: PopupNav | undefined =
    frozen === null || at < 0
      ? undefined
      : {
          previousId: frozen[at - 1]?.id ?? null,
          nextId: frozen[at + 1]?.id ?? null,
          position: `${page * PAGE_SIZE + at + 1} of ${total}`,
        };
  const closePopup = useCallback(() => {
    setQuery({ open: "" }, { replace: true });
    void load(true);
  }, [setQuery, load]);

  const first = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const last = Math.min(total, page * PAGE_SIZE + items.length);
  const text = useMemo(() => periodText(raw), [raw]);

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Passed means the backend found a vehicle for the plate the gate read. Exact: every digit matched. Twin cameras count twice. Bold:
        one of the slowest 1 in 20.
      </p>
      <div className="flex flex-wrap items-end gap-3 md:justify-end">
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
          options={[...(raw.from ? [{ value: "dates", label: text }] : []), ...WINDOWS.map((w) => ({ value: w.hours, label: w.label }))]}
        />
        <div className="flex flex-col gap-1">
          <label htmlFor="passed-search" className="text-xs text-muted-foreground">
            Plate
          </label>
          <Input id="passed-search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="1871" className="h-9 w-28" />
        </div>
      </div>

      {summaryError && (
        <Alert variant="destructive">
          <AlertDescription>Totals could not be loaded: {summaryError}</AlertDescription>
        </Alert>
      )}
      {summary === null ? (
        !summaryError && <Skeleton className="h-40 w-full" />
      ) : (
        <>
          <PassedTotals summary={summary} versions={versions} period={text} />
          {asOf && <p className="text-xs text-muted-foreground">Totals as of {clock(asOf)}.</p>}
        </>
      )}

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="text-right">When</TableHead>
              <TableHead className="hidden md:table-cell">Gate</TableHead>
              <TableHead>Plate</TableHead>
              <TableHead>Matched on</TableHead>
              <TableHead>Controller</TableHead>
              <TableHead className="hidden text-right lg:table-cell">Vehicle front</TableHead>
              <TableHead className="hidden text-right lg:table-cell">Number plate</TableHead>
              <TableHead className="hidden text-right lg:table-cell">Plate reading</TableHead>
              <TableHead className="hidden text-right lg:table-cell">Backend check</TableHead>
              <TableHead className="text-right">Whole pass</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading
              ? Array.from({ length: 6 }, (_, i) => (
                  <TableRow key={i}>
                    <TableCell colSpan={COLUMNS}>
                      <Skeleton className="h-8 w-full" />
                    </TableCell>
                  </TableRow>
                ))
              : items.map((item) => <Row key={item.id} item={item} steps={summary?.steps} onOpen={(id) => setQuery({ open: id })} />)}
            {!loading && items.length === 0 && (
              <TableRow>
                <TableCell colSpan={COLUMNS} className="py-10 text-center text-sm text-muted-foreground">
                  No captures passed by the backend in this period. Widen the time.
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
      <CaptureDialog openId={raw.open} nav={nav} light onOpen={(id) => setQuery({ open: id }, { replace: true })} onClose={closePopup} />
    </div>
  );
}

function Time({ ms, slow, className }: { ms: number | null | undefined; slow: boolean; className?: string }) {
  return <TableCell className={cn("text-right tabular-nums", slow && "font-bold", className)}>{formatMs(ms)}</TableCell>;
}

function Row({ item, steps, onOpen }: { item: CheckItem; steps: PassedSteps | undefined; onOpen: (id: string) => void }) {
  const event = item.event;
  const timings = event?.timings;
  const step = (ms: number | null | undefined, of: keyof PassedSteps) => isSlow(ms, steps?.[of]);
  return (
    <TableRow className="cursor-pointer" onClick={() => onOpen(item.id)}>
      <TableCell className="text-right text-sm tabular-nums" title={item.at ? clock(item.at) : undefined}>
        {ago(item.at)}
      </TableCell>
      <TableCell className="hidden md:table-cell">
        <div>{event?.gate ?? "Gate capture"}</div>
        <div className="text-xs text-muted-foreground">{event?.camera_id ?? item.device}</div>
      </TableCell>
      <TableCell className="font-mono text-base font-semibold">{item.plate ?? "No plate"}</TableCell>
      <TableCell className="text-sm">{matchedOn(event?.verification ?? null)}</TableCell>
      <TableCell className="text-sm">{handoverShort(event?.handover ?? null)}</TableCell>
      <Time ms={timings?.vehicle_ms} slow={step(timings?.vehicle_ms, "vehicle")} className="hidden lg:table-cell" />
      <Time ms={timings?.plate_ms} slow={step(timings?.plate_ms, "plate")} className="hidden lg:table-cell" />
      <Time ms={timings?.ocr_ms} slow={step(timings?.ocr_ms, "digits")} className="hidden lg:table-cell" />
      <Time ms={timings?.backend_ms} slow={step(timings?.backend_ms, "backend")} className="hidden lg:table-cell" />
      <Time ms={timings?.total_ms} slow={step(timings?.total_ms, "whole")} />
    </TableRow>
  );
}
