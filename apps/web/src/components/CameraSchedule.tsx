import { useState } from "react";
import type { CameraDetail, CameraSchedule as Schedule, CameraVersion, ScheduleRow } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { clock } from "../lib/time";

const AT_LABEL = { clock: "At a time", sunrise: "Sunrise", sunset: "Sunset" } as const;

interface Draft {
  at: ScheduleRow["at"];
  time: string;
  offset: string;
  version: string;
}

const toDraft = (row: ScheduleRow): Draft => ({
  at: row.at,
  time: row.time ?? "06:00",
  offset: String(row.offset_minutes),
  version: String(row.version),
});

function toRow(d: Draft): ScheduleRow | string {
  const version = Number(d.version);
  if (!Number.isInteger(version)) return "Pick a version for every row.";
  if (d.at === "clock") {
    if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(d.time)) return "A time looks like 06:30.";
    return { at: "clock", time: d.time, offset_minutes: 0, version };
  }
  const offset = Number(d.offset);
  if (!Number.isInteger(offset) || Math.abs(offset) > 180) return "The offset is whole minutes, up to 180 either way.";
  return { at: d.at, time: null, offset_minutes: offset, version };
}

export function CameraSchedule({
  gate,
  camera,
  detail,
  onSaved,
}: {
  gate: string;
  camera: string;
  detail: CameraDetail;
  onSaved: (next: CameraDetail) => void;
}) {
  const api = useApi();
  const usable = detail.versions.filter((v: CameraVersion) => v.state === "applied");
  const [paused, setPaused] = useState(detail.schedule.paused);
  const [rows, setRows] = useState<Draft[]>(detail.schedule.rows.map(toDraft));
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const change = (index: number, patch: Partial<Draft>) => {
    setSaved(false);
    setRows(rows.map((r, i) => (i === index ? { ...r, ...patch } : r)));
  };
  const first = String(usable[usable.length - 1]?.version ?? 0);
  const add = () => {
    setSaved(false);
    setRows([...rows, { at: "clock", time: "06:00", offset: "0", version: first }]);
  };
  const remove = (index: number) => {
    setSaved(false);
    setRows(rows.filter((_, i) => i !== index));
  };

  const save = async () => {
    const parsed = rows.map(toRow);
    const bad = parsed.find((r): r is string => typeof r === "string");
    if (bad) {
      setError(bad);
      return;
    }
    const body: Schedule = { paused, rows: parsed as Schedule["rows"] }; // the generated type is a 12-slot tuple; the hub enforces the cap;
    try {
      onSaved(await api.saveSchedule(gate, camera, body));
      setError(null);
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="space-y-3">
      <h3 className="text-sm font-medium">Schedule</h3>
      <p className="text-sm text-muted-foreground">
        The gate puts the chosen version on the camera at each moment, once a day. A version you save by hand stays until the next moment.
      </p>
      {!detail.has_place && (
        <Alert>
          <AlertDescription>Set the time zone and place of this gate (on the gate page) to use sunrise and sunset.</AlertDescription>
        </Alert>
      )}
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {rows.length > 0 && (
        <div className="overflow-x-auto rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>When</TableHead>
                <TableHead>Time or offset</TableHead>
                <TableHead>Version</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((r, i) => (
                <TableRow key={i}>
                  <TableCell>
                    <select aria-label={`When, row ${i + 1}`} className="h-9 rounded-md border bg-background px-2 text-sm" value={r.at} onChange={(e) => change(i, { at: e.target.value as Draft["at"] })}>
                      {(Object.keys(AT_LABEL) as (keyof typeof AT_LABEL)[]).map((k) => (
                        <option key={k} value={k} disabled={k !== "clock" && !detail.has_place}>
                          {AT_LABEL[k]}
                        </option>
                      ))}
                    </select>
                  </TableCell>
                  <TableCell>
                    {r.at === "clock" ? (
                      <Input aria-label={`Time, row ${i + 1}`} className="w-24" value={r.time} onChange={(e) => change(i, { time: e.target.value })} />
                    ) : (
                      <span className="flex items-center gap-2 text-sm">
                        <Input aria-label={`Offset in minutes, row ${i + 1}`} className="w-24" inputMode="numeric" value={r.offset} onChange={(e) => change(i, { offset: e.target.value })} />
                        minutes (negative is before)
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    <select aria-label={`Version, row ${i + 1}`} className="h-9 rounded-md border bg-background px-2 text-sm" value={r.version} onChange={(e) => change(i, { version: e.target.value })}>
                      {usable.map((v) => (
                        <option key={v.version} value={v.version}>
                          v{v.version}
                        </option>
                      ))}
                    </select>
                  </TableCell>
                  <TableCell className="text-right">
                    <Button size="sm" variant="ghost" onClick={() => remove(i)}>
                      Remove
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="outline" disabled={rows.length >= 12} onClick={add}>
          Add a row
        </Button>
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={paused}
            onChange={(e) => {
              setSaved(false);
              setPaused(e.target.checked);
            }}
          />
          Pause the schedule
        </label>
        <Button onClick={() => void save()}>Save the schedule</Button>
        {saved && <span role="status" className="text-sm text-muted-foreground">Saved. The gate picks it up within a minute.</span>}
      </div>
      {detail.switches.length > 0 && (
        <div className="overflow-x-auto rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Scheduled change</TableHead>
                <TableHead>When</TableHead>
                <TableHead>Result</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {detail.switches.slice(0, 10).map((s, i) => (
                <TableRow key={i}>
                  <TableCell>Scheduled: v{s.version}</TableCell>
                  <TableCell>{clock(s.at)}</TableCell>
                  <TableCell>{s.ok ? "Applied" : `Failed: ${s.error ?? ""}`}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
