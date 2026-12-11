import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { ArrowDown, ArrowUp, RefreshCw } from "lucide-react";
import type { AnalyticsView, DeviceView, VehicleCounts } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { CaptureChart, GroupBar, PatternDefs, Swatch, type Bar } from "../components/CaptureChart";
import { Filter } from "../components/Filter";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableFooter, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import {
  ANALYTICS_DEFAULTS,
  MAX_SPAN_DAYS,
  MIN_READS_FOR_RATE,
  RANGES,
  SPLITS,
  SPLIT_LABEL,
  SEGMENTS,
  UNREAD,
  addDays,
  bucketAxis,
  bucketLabel,
  captureLink,
  confirmedLine,
  daysBetween,
  filterCount,
  groupSlice,
  mediumDay,
  notRead,
  omanDay,
  parseAnalytics,
  parseSort,
  rateOf,
  rateText,
  shortDay,
  toAnalyticsQuery,
  type Slice,
  type SortKey,
} from "../lib/analytics";
import { checkLink } from "../lib/check";
import { ago } from "../lib/time";
import { useQueryState } from "../lib/urlState";

const RANGE_LABEL: Record<(typeof RANGES)[number], string> = { "7d": "7 days", "30d": "30 days", "90d": "90 days", all: "All time" };
const GROUPS_SHOWN = 8;
const BACKEND_OPTIONS = [
  { value: "", label: "Any" },
  { value: "found", label: "Confirmed by backend" },
  { value: "not_found", label: "Backend does not know it" },
  { value: "rejected", label: "Backend refused it" },
  { value: "error", label: "Backend error or no answer" },
  { value: "unasked", label: "Not asked, no result" },
];

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

/** A count that opens the captures behind it, or plain zero. */
function Count({ n, to }: { n: number; to: string }) {
  if (n === 0) return <span className="tabular-nums text-muted-foreground">0</span>;
  return (
    <Link to={to} className="tabular-nums underline underline-offset-2 focus-visible:outline-2">
      {n}
    </Link>
  );
}

/** Text that is applied when the person leaves the box or presses Enter, so a half-typed value is never sent. */
function TextFilter({ label, value, placeholder, onCommit }: { label: string; value: string; placeholder: string; onCommit: (value: string) => void }) {
  const [typed, setTyped] = useState(value);
  useEffect(() => setTyped(value), [value]);
  const commit = () => typed.trim() !== value && onCommit(typed.trim());
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs text-muted-foreground">
        {label}
        <Input
          value={typed}
          placeholder={placeholder}
          onChange={(e) => setTyped(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => e.key === "Enter" && commit()}
          className="mt-1 h-9 w-32 text-sm text-foreground"
        />
      </label>
    </div>
  );
}

export function CaptureAnalytics() {
  const api = useApi();
  const [raw, setQuery] = useQueryState(ANALYTICS_DEFAULTS);
  const values = parseAnalytics(raw);
  const request = toAnalyticsQuery(values);
  const requestKey = JSON.stringify(request);

  const [data, setData] = useState<AnalyticsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [devices, setDevices] = useState<DeviceView[]>([]);
  const [showFilters, setShowFilters] = useState(filterCount(values) > 0);
  const [showTable, setShowTable] = useState(false);
  const [allGroups, setAllGroups] = useState(false);

  useEffect(() => {
    api
      .edgeDevices()
      .then((page) => setDevices(page.items))
      .catch(() => setDevices([]));
  }, [api]);

  const load = useCallback(
    async (isCurrent: () => boolean = () => true) => {
      setLoading(true);
      try {
        const fetched = await api.edgeAnalytics(JSON.parse(requestKey));
        if (!isCurrent()) return;
        setData(fetched);
        setError(null);
      } catch (e) {
        if (isCurrent()) setError(message(e));
      } finally {
        if (isCurrent()) setLoading(false);
      }
    },
    [api, requestKey],
  );
  useEffect(() => {
    let current = true;
    void load(() => current);
    return () => {
      current = false;
    };
  }, [load]);

  const today = data ? omanDay(data.today.now) : "";
  const gateCameras = useMemo(() => {
    const own = devices.filter((d) => !values.gate || d.id === values.gate).flatMap((d) => Object.keys(d.camera_status));
    return [...new Set([...own, ...(data?.cameras.map((c) => c.camera_id) ?? [])])].sort();
  }, [devices, values.gate, data]);

  const link = (slice: Slice) => captureLink(values, slice);
  const dayLink = (day: string, extra: Partial<Slice> = {}) => link({ from: day, to: day, ...extra });
  const rangeLink = (extra: Partial<Slice> = {}) => (data ? link({ from: data.first_day, to: data.last_day, ...extra }) : checkLink("gate"));

  const grain = data?.grain ?? "day";
  const spanLink = (start: string, end: string, extra: Partial<Slice> = {}) => link({ from: start, to: end, ...extra });
  const bars: Bar[] = (data?.buckets ?? []).map((b) => ({
    key: b.start,
    axis: bucketAxis(b, grain),
    label: bucketLabel(b, grain),
    note: b.start <= today && today <= b.end ? "so far" : "",
    counts: b,
    href: spanLink(b.start, b.end),
  }));
  const sort = parseSort(raw.sort);
  const sortBy = (key: SortKey) => setQuery({ sort: key === sort.key && !sort.ascending ? `${key}-asc` : key });
  const rows = useMemo(() => {
    const value = (b: VehicleCounts & { start: string }): number | string => {
      if (sort.key === "day") return b.start;
      if (sort.key === "rate") return rateOf(b) ?? -1;
      return b[sort.key];
    };
    const sorted = [...(data?.buckets ?? [])].sort((a, b) => (value(a) < value(b) ? -1 : value(a) > value(b) ? 1 : a.start < b.start ? -1 : 1));
    return sort.ascending ? sorted : sorted.reverse();
  }, [data, sort.key, sort.ascending]);

  const customFrom = values.from;
  const customTo = values.to;
  const latest = today || addDays(new Date().toISOString().slice(0, 10), 0);
  const endDay = customTo || latest;
  const startMin = addDays(endDay, -MAX_SPAN_DAYS);
  const pickedDays = customFrom ? daysBetween(customFrom, endDay) + 1 : 0;

  const totals = data?.totals;
  const groups = data?.groups ?? [];
  const shownGroups = allGroups ? groups : groups.slice(0, GROUPS_SHOWN);
  const groupTop = Math.max(1, ...groups.map((g) => g.seen));
  const empty = !loading && !error && data !== null && data.totals.seen === 0;

  return (
    <div className={`space-y-6 transition-opacity ${loading && data ? "opacity-60" : ""}`} aria-busy={loading}>
      <PatternDefs />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link to={checkLink("gate")} className="text-sm underline underline-offset-2 focus-visible:outline-2">
          Back to captures
        </Link>
        <p className="text-sm text-muted-foreground">Days are Oman time{data ? ` (${data.zone})` : ""}.</p>
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertDescription>
            {error}{" "}
            <Button type="button" size="sm" variant="outline" onClick={() => void load()}>
              Try again
            </Button>
          </AlertDescription>
        </Alert>
      )}

      <section aria-labelledby="strip-title" className="space-y-3">
        <h2 id="strip-title" className="text-base font-semibold">
          Today and yesterday
        </h2>
        {data?.strip_unavailable ? (
          <p className="text-sm text-muted-foreground">The last week holds too many captures to count here. Pick one gate or one camera.</p>
        ) : (
          <div className="overflow-x-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Day</TableHead>
                  <TableHead className="text-right">Vehicles seen</TableHead>
                  <TableHead className="text-right">Plates read</TableHead>
                  <TableHead>Confirmed by backend</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data
                  ? ([
                      { name: "Today, so far", day: today, counts: data.today.today },
                      { name: "Yesterday", day: addDays(today, -1), counts: data.today.yesterday },
                    ] as const).map((row) => (
                      <TableRow key={row.name}>
                        <TableCell>
                          {row.name} <span className="text-muted-foreground">{shortDay(row.day)}</span>
                        </TableCell>
                        <TableCell className="text-right">
                          <Count n={row.counts.seen} to={dayLink(row.day)} />
                        </TableCell>
                        <TableCell className="text-right">
                          <Count n={row.counts.read} to={dayLink(row.day, { decision: "read" })} />
                        </TableCell>
                        <TableCell>
                          <Link to={dayLink(row.day, { backend: "found" })} className="underline underline-offset-2 focus-visible:outline-2">
                            {confirmedLine(row.counts)}
                          </Link>
                        </TableCell>
                      </TableRow>
                    ))
                  : [0, 1].map((i) => (
                      <TableRow key={i}>
                        <TableCell colSpan={4}>
                          <Skeleton className="h-6 w-full" />
                        </TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
          </div>
        )}
        {data && data.cameras.length > 0 && (
          <div className="overflow-x-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Gate</TableHead>
                  <TableHead>Camera</TableHead>
                  <TableHead>Gate is</TableHead>
                  <TableHead>Last capture</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.cameras.map((c) => (
                  <TableRow key={`${c.device_id}/${c.camera_id}`}>
                    <TableCell>{c.gate}</TableCell>
                    <TableCell className="font-mono">{c.camera_id}</TableCell>
                    <TableCell>{c.online ? "Online" : "Offline"}</TableCell>
                    <TableCell>{c.last_capture_at ? ago(c.last_capture_at) : "None in the last 7 days"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </section>

      <section aria-label="Range and filters" className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Range" className="flex flex-wrap gap-2">
            {RANGES.map((range) => (
              <Button key={range} type="button" size="sm" variant={!customFrom && values.range === range ? "default" : "outline"} aria-pressed={!customFrom && values.range === range} onClick={() => setQuery({ range, from: "", to: "" })}>
                {RANGE_LABEL[range]}
              </Button>
            ))}
            <Button type="button" size="sm" variant={customFrom ? "default" : "outline"} aria-pressed={Boolean(customFrom)} onClick={() => setQuery({ from: customFrom || addDays(latest, -6), to: "" })}>
              Pick dates
            </Button>
          </div>
          <Button type="button" size="sm" variant="outline" aria-expanded={showFilters} onClick={() => setShowFilters((open) => !open)}>
            Filters ({filterCount(values)})
          </Button>
          <Button type="button" size="sm" variant="ghost" disabled={loading} onClick={() => void load()}>
            <RefreshCw className="size-4" aria-hidden="true" /> Refresh
          </Button>
        </div>
        {customFrom && (
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex flex-col gap-1">
              <label htmlFor="range-from" className="text-xs text-muted-foreground">
                From
              </label>
              <Input id="range-from" type="date" value={customFrom} min={startMin} max={endDay} onChange={(e) => e.target.value && setQuery({ from: e.target.value })} className="h-9 w-40" />
            </div>
            <div className="flex flex-col gap-1">
              <label htmlFor="range-to" className="text-xs text-muted-foreground">
                To
              </label>
              <Input id="range-to" type="date" value={customTo || latest} min={customFrom} max={latest} onChange={(e) => e.target.value && setQuery({ to: e.target.value })} className="h-9 w-40" />
            </div>
            <p className="pb-2 text-sm text-muted-foreground">{pickedDays} days.</p>
          </div>
        )}
        {showFilters && (
          <div className="flex flex-wrap items-end gap-3 rounded-md border p-3">
            <Filter label="Gate" value={values.gate} onChange={(gate) => setQuery({ gate, camera: "" })} options={[{ value: "", label: "All gates" }, ...devices.map((d) => ({ value: d.id, label: d.name || d.gate }))]} />
            <Filter label="Camera" value={values.camera} onChange={(camera) => setQuery({ camera })} options={[{ value: "", label: "All cameras" }, ...gateCameras.map((c) => ({ value: c, label: c }))]} />
            <Filter label="Backend answer" value={values.backend} onChange={(backend) => setQuery({ backend })} options={BACKEND_OPTIONS} />
            <TextFilter label="Camera version" value={values.version} placeholder="any" onCommit={(version) => setQuery({ version })} />
            <TextFilter label="Release" value={values.release} placeholder="any" onCommit={(release) => setQuery({ release })} />
            <Filter label="Same truck" value={values.twins} onChange={(twins) => setQuery({ twins })} options={[{ value: "", label: "First camera only" }, { value: "show", label: "Both cameras" }]} />
            <Button type="button" size="sm" variant="ghost" onClick={() => setQuery({ gate: "", camera: "", backend: "", version: "", release: "", twins: "" })}>
              Clear filters
            </Button>
            <p className="basis-full text-xs text-muted-foreground">Type none in version or release for captures from before they were recorded. Choosing a backend answer counts only the plates that were read.</p>
          </div>
        )}
      </section>

      <section aria-labelledby="numbers-title" className="space-y-3">
        <h2 id="numbers-title" className="text-base font-semibold">
          {data ? `${mediumDay(data.first_day)} to ${mediumDay(data.last_day)}` : "This range"}
        </h2>
        {loading && !data ? (
          <Skeleton className="h-20 w-full" />
        ) : totals ? (
          <div className="space-y-2">
            <div className="flex flex-wrap items-end gap-x-10 gap-y-3">
              <div>
                <p className="text-sm text-muted-foreground">Plates read</p>
                <p className="text-4xl font-semibold tabular-nums" data-testid="big-read">
                  <Link to={rangeLink({ decision: "read" })} className="hover:underline focus-visible:outline-2">
                    {totals.read}
                  </Link>
                </p>
              </div>
              <div>
                <p className="text-sm text-muted-foreground">Confirmed by backend</p>
                <p className="text-4xl font-semibold tabular-nums" data-testid="big-confirmed">
                  <Link to={rangeLink({ backend: "found" })} className="hover:underline focus-visible:outline-2">
                    {totals.confirmed}
                  </Link>
                </p>
              </div>
              <p className="text-sm text-muted-foreground">
                Vehicles seen{" "}
                <Link to={rangeLink()} className="tabular-nums underline underline-offset-2 focus-visible:outline-2">
                  {totals.seen}
                </Link>
              </p>
            </div>
            <p className="text-sm" data-testid="range-rate">
              {confirmedLine(totals)}
              {totals.read > 0 && ` (${rateText(totals)})`}.
            </p>
            <p className="text-sm text-muted-foreground">Confirmed means the backend knew the plate.</p>
          </div>
        ) : null}
      </section>

      <section aria-labelledby="chart-title" className="space-y-3">
        <h2 id="chart-title" className="text-base font-semibold">
          Vehicles per {grain}
        </h2>
        {grain === "week" && <p className="text-sm text-muted-foreground">Weeks start on Monday. The first and last week may be cut short by the dates.</p>}
        {grain === "month" && <p className="text-sm text-muted-foreground">The range is long, so each bar is a month.</p>}
        {loading && !data ? (
          <Skeleton className="h-56 w-full" />
        ) : empty ? (
          <p className="rounded-md border p-6 text-center text-sm text-muted-foreground">No captures on these days with these filters. Widen the days or clear a filter.</p>
        ) : data && totals ? (
          <div className="grid gap-4 md:grid-cols-[1fr_auto]">
            <CaptureChart bars={bars} />
            <ul aria-label="What the parts of a bar mean" className="space-y-1 text-sm md:pt-3">
              <li className="flex items-center gap-2">
                <Swatch token={UNREAD.token} pattern={UNREAD.pattern} />
                <span>{UNREAD.label}</span>
                <span className="ml-auto pl-3 tabular-nums">
                  <Count n={notRead(totals)} to={rangeLink({ decision: "not_read", backend: "" })} />
                </span>
              </li>
              {[...SEGMENTS].reverse().map((segment) => (
                <li key={segment.key} className="flex items-center gap-2">
                  <Swatch token={segment.token} pattern={segment.pattern} />
                  <span>{segment.label}</span>
                  <span className="ml-auto pl-3 tabular-nums">
                    <Count n={totals[segment.key]} to={rangeLink({ backend: segment.backend })} />
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      {data && !empty && (
        <section aria-labelledby="split-title" className="space-y-3">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <h2 id="split-title" className="text-base font-semibold">
              {values.split ? `By ${SPLIT_LABEL[values.split as (typeof SPLITS)[number]].toLowerCase()}` : "Split the numbers"}
            </h2>
            <Filter label="Split by" value={values.split} onChange={(split) => { setQuery({ split }); setAllGroups(false); }} options={SPLITS.map((value) => ({ value, label: SPLIT_LABEL[value] }))} />
          </div>
          {values.split && groups.length > 0 && (
            <>
              <div className="overflow-x-auto rounded-md border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>{SPLIT_LABEL[values.split as (typeof SPLITS)[number]]}</TableHead>
                      <TableHead className="w-full min-w-32">Breakdown</TableHead>
                      <TableHead className="text-right">Seen</TableHead>
                      <TableHead className="text-right">Read</TableHead>
                      <TableHead>Confirmed by backend</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {shownGroups.map((g) => (
                      <TableRow key={g.key}>
                        <TableCell className="whitespace-nowrap">
                          <Link to={link(groupSlice(g, data.first_day, data.last_day))} className="underline underline-offset-2 focus-visible:outline-2">
                            {g.label}
                          </Link>
                        </TableCell>
                        <TableCell>
                          <GroupBar counts={g} top={groupTop} />
                        </TableCell>
                        <TableCell className="text-right tabular-nums">{g.seen}</TableCell>
                        <TableCell className="text-right tabular-nums">{g.read}</TableCell>
                        <TableCell>
                          <Link to={link({ ...groupSlice(g, data.first_day, data.last_day), backend: "found" })} className="underline underline-offset-2 focus-visible:outline-2">
                            {confirmedLine(g)}
                            {g.read > 0 && ` (${rateText(g)})`}
                          </Link>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              {groups.length > GROUPS_SHOWN && (
                <Button type="button" size="sm" variant="outline" onClick={() => setAllGroups((all) => !all)}>
                  {allGroups ? `Show the top ${GROUPS_SHOWN}` : `Show all ${groups.length}`}
                </Button>
              )}
              <p className="text-xs text-muted-foreground">Groups are ordered by plates read. Unknown means the version or release was not recorded.</p>
            </>
          )}
        </section>
      )}

      {data && !empty && (
        <section aria-labelledby="table-title" className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 id="table-title" className="text-base font-semibold">
              {grain === "day" ? "Day by day" : grain === "week" ? "Week by week" : "Month by month"}
            </h2>
            <Button type="button" size="sm" variant="outline" className="md:hidden" aria-expanded={showTable} onClick={() => setShowTable((open) => !open)}>
              {showTable ? "Hide table" : "Show as table"}
            </Button>
          </div>
          <div className={`overflow-x-auto rounded-md border ${showTable ? "" : "hidden md:block"}`}>
            <Table>
              <TableHeader>
                <TableRow>
                  {(
                    [
                      ["day", grain === "day" ? "Day" : grain === "week" ? "Week" : "Month", ""],
                      ["seen", "Vehicles seen", "text-right"],
                      ["read", "Plates read", "text-right"],
                      ["confirmed", "Confirmed", "text-right"],
                      ["rate", "Rate", "text-right"],
                      ["not_found", "Not known", "text-right"],
                      ["rejected", "Refused", "text-right"],
                      ["error", "No answer", "text-right"],
                      ["unasked", "Not asked", "text-right"],
                    ] as const
                  ).map(([key, label, align]) => (
                    <TableHead key={key} className={align} aria-sort={sort.key === key ? (sort.ascending ? "ascending" : "descending") : "none"}>
                      <button type="button" onClick={() => sortBy(key)} className="inline-flex items-center gap-1 font-medium focus-visible:outline-2">
                        {label}
                        {sort.key === key && (sort.ascending ? <ArrowUp className="size-3" aria-hidden="true" /> : <ArrowDown className="size-3" aria-hidden="true" />)}
                      </button>
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((b) => (
                  <TableRow key={b.start}>
                    <TableCell className="whitespace-nowrap">
                      <Link to={spanLink(b.start, b.end)} className="underline underline-offset-2 focus-visible:outline-2">
                        {grain === "day" ? shortDay(b.start) : bucketLabel(b, grain)}
                      </Link>
                      {b.start <= today && today <= b.end && <span className="ml-1 text-muted-foreground">so far</span>}
                    </TableCell>
                    <TableCell className="text-right">
                      <Count n={b.seen} to={spanLink(b.start, b.end)} />
                    </TableCell>
                    <TableCell className="text-right">
                      <Count n={b.read} to={spanLink(b.start, b.end, { decision: "read" })} />
                    </TableCell>
                    <TableCell className="text-right">
                      <Count n={b.confirmed} to={spanLink(b.start, b.end, { backend: "found" })} />
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{b.read === 0 ? "" : rateText(b)}</TableCell>
                    <TableCell className="text-right">
                      <Count n={b.not_found} to={spanLink(b.start, b.end, { backend: "not_found" })} />
                    </TableCell>
                    <TableCell className="text-right">
                      <Count n={b.rejected} to={spanLink(b.start, b.end, { backend: "rejected" })} />
                    </TableCell>
                    <TableCell className="text-right">
                      <Count n={b.error} to={spanLink(b.start, b.end, { backend: "error" })} />
                    </TableCell>
                    <TableCell className="text-right">
                      <Count n={b.unasked} to={spanLink(b.start, b.end, { backend: "unasked" })} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
              {totals && (
                <TableFooter>
                  <TableRow>
                    <TableCell>All</TableCell>
                    <TableCell className="text-right tabular-nums">{totals.seen}</TableCell>
                    <TableCell className="text-right tabular-nums">{totals.read}</TableCell>
                    <TableCell className="text-right tabular-nums">{totals.confirmed}</TableCell>
                    <TableCell className="text-right tabular-nums">{totals.read === 0 ? "" : rateText(totals)}</TableCell>
                    <TableCell className="text-right tabular-nums">{totals.not_found}</TableCell>
                    <TableCell className="text-right tabular-nums">{totals.rejected}</TableCell>
                    <TableCell className="text-right tabular-nums">{totals.error}</TableCell>
                    <TableCell className="text-right tabular-nums">{totals.unasked}</TableCell>
                  </TableRow>
                </TableFooter>
              )}
            </Table>
          </div>
          <p className="text-xs text-muted-foreground">
            Plates read is Confirmed + Not known + Refused + No answer + Not asked. A rate shows from {MIN_READS_FOR_RATE} reads.
          </p>
        </section>
      )}
    </div>
  );
}
