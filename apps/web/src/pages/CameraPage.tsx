import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import type { CameraDetail, CameraValues, CameraVersion } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { CameraSchedule } from "../components/CameraSchedule";
import { CopyVersion } from "../components/CopyVersion";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { PRESETS, SETTINGS, STATUS, changedNames, type SettingName } from "../lib/cameras";
import { clock } from "../lib/time";

const REFRESH_MS = 3000;

type Draft = Record<SettingName, string>;

const OPTIONAL: SettingName[] = ["shutter_slowest", "gain_max", "day_night"];

const toDraft = (values: CameraValues): Draft =>
  Object.fromEntries(SETTINGS.map((s) => [s.name, String(values[s.name] ?? "")])) as Draft;

function fromDraft(draft: Draft, detail: CameraDetail): { values: CameraValues | null; problem: string | null } {
  const values: Record<string, string | number | null> = {};
  for (const s of SETTINGS) {
    const text = draft[s.name];
    if (s.name === "exposure_mode" || s.name === "day_night") {
      values[s.name] = text === "" ? null : text;
      continue;
    }
    if (text.trim() === "" && OPTIONAL.includes(s.name)) {
      values[s.name] = null;
      continue;
    }
    const limit = detail.limits[s.name];
    const number = Number(text);
    if (text.trim() === "" || !Number.isInteger(number) || (limit && (number < limit.min || number > limit.max))) {
      return { values: null, problem: `${s.label} must be a whole number from ${limit?.min ?? 0} to ${limit?.max ?? 0}.` };
    }
    values[s.name] = number;
  }
  return { values: values as unknown as CameraValues, problem: null };
}

const stateLabel = (v: CameraVersion) =>
  v.state === "applied" ? "Applied" : v.state === "pending" ? "Applying" : "Failed";

export function CameraPage() {
  const api = useApi();
  const { gateId = "", cameraId = "" } = useParams();
  const [detail, setDetail] = useState<CameraDetail | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [copying, setCopying] = useState<CameraVersion | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const next = await api.camera(gateId, cameraId);
      setDetail(next);
      setDraft((now) => now ?? toDraft(next.active ?? next.last_read ?? next.versions[0]!.values));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "something went wrong");
    }
  }, [api, gateId, cameraId]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const act = async (run: () => Promise<CameraDetail>, done: string) => {
    setMessage(null);
    try {
      const next = await run();
      setDetail(next);
      setError(null);
      setMessage(done);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  if (detail === null || draft === null) {
    return error ? (
      <Alert variant="destructive">
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    ) : (
      <Skeleton className="h-40 w-full" />
    );
  }

  const row = detail.camera;
  const status = STATUS[row.status] ?? { label: row.status, tone: "secondary" as const };
  const active = detail.active;
  const parsed = fromDraft(draft, detail);
  const changes = parsed.values && active ? changedNames(parsed.values, active) : [];
  const busy = row.pending_version !== null;
  const edit = (name: SettingName, value: string) => setDraft({ ...draft, [name]: value });
  const preset = (values: Partial<CameraValues>) =>
    setDraft({ ...draft, ...Object.fromEntries(Object.entries(values).map(([k, v]) => [k, String(v)])) });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Link className="text-sm text-muted-foreground underline-offset-4 hover:underline" to="/cameras">
          Cameras
        </Link>
        <h2 className="text-lg font-medium">
          {row.camera_id} at {row.gate}
        </h2>
        <Badge variant="outline">{row.active_version === null ? "Not read yet" : `v${row.active_version}`}</Badge>
        <Badge variant={status.tone}>{status.label}</Badge>
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {message && (
        <Alert role="status">
          <AlertDescription>{message}</AlertDescription>
        </Alert>
      )}
      {row.drift.length > 0 && (
        <Alert variant="destructive">
          <AlertDescription>
            Changed outside this page: {row.drift.join(", ")}. The picture is not what v{row.active_version} says. Captures taken now show no version.
          </AlertDescription>
        </Alert>
      )}
      {row.last_error && (
        <Alert variant="destructive">
          <AlertDescription>The gate could not use the camera: {row.last_error}</AlertDescription>
        </Alert>
      )}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            disabled={detail.snapshot_waiting}
            onClick={() => void act(() => api.askForPicture(gateId, cameraId), "Asked the gate for a picture. It arrives within a minute.")}
          >
            {detail.snapshot_waiting ? "Waiting for the gate" : "Take a picture"}
          </Button>
          {detail.snapshot && (
            <span className="text-sm text-muted-foreground">
              Taken at {clock(detail.snapshot.taken_at)}, settings {detail.snapshot.settings_version === null ? "not known (changed outside this page)" : `v${detail.snapshot.settings_version}`}
            </span>
          )}
        </div>
        {detail.snapshot?.error && <p className="text-sm text-destructive">{detail.snapshot.error}</p>}
        {detail.snapshot?.url && <img alt={`Latest picture from ${row.camera_id}`} className="max-h-[480px] rounded-md border" src={detail.snapshot.url} />}
      </div>
      {busy && <p className="text-sm text-muted-foreground">v{row.pending_version} is being applied. The gate reports within a minute.</p>}

      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Setting</TableHead>
              <TableHead>On the camera</TableHead>
              <TableHead>New value</TableHead>
              <TableHead>About</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {SETTINGS.map((s) => {
              const limit = detail.limits[s.name];
              return (
                <TableRow key={s.name}>
                  <TableCell className="font-medium">{s.label}</TableCell>
                  <TableCell>{String((detail.last_read ?? active)?.[s.name] ?? "")}</TableCell>
                  <TableCell>
                    {s.name === "exposure_mode" ? (
                      <select aria-label={s.label} className="h-9 rounded-md border bg-background px-2 text-sm" value={draft[s.name]} onChange={(e) => edit(s.name, e.target.value)}>
                        <option value="automatic">Automatic</option>
                        <option value="manual">Manual</option>
                      </select>
                    ) : s.name === "day_night" ? (
                      <select aria-label={s.label} className="h-9 rounded-md border bg-background px-2 text-sm" value={draft[s.name]} onChange={(e) => edit(s.name, e.target.value)}>
                        <option value="">Leave as it is</option>
                        <option value="automatic">Automatic</option>
                        <option value="day">Day</option>
                        <option value="night">Night</option>
                      </select>
                    ) : (
                      <Input aria-label={s.label} className="w-28" inputMode="numeric" value={draft[s.name]} onChange={(e) => edit(s.name, e.target.value)} />
                    )}
                  </TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {limit ? `${limit.min} to ${limit.max}. ` : ""}
                    {s.hint}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
      {parsed.problem && <p className="text-sm text-destructive">{parsed.problem}</p>}

      <div className="flex flex-wrap items-center gap-2">
        <Input aria-label="Note" className="w-64" placeholder="Note (optional)" maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
        <Button
          disabled={busy || parsed.values === null || changes.length === 0}
          onClick={() =>
            parsed.values &&
            void act(
              () => api.saveCamera(gateId, cameraId, { values: parsed.values as CameraValues, note, base_version: row.active_version }),
              "Saved. The gate is applying it.",
            ).then(() => setNote(""))
          }
        >
          {changes.length === 0 ? "Save as a new version" : `Save as a new version (${changes.length} change${changes.length === 1 ? "" : "s"})`}
        </Button>
        {PRESETS.map((p) => (
          <Button key={p.label} variant="outline" onClick={() => preset(p.values)}>
            Fill in {p.label}
          </Button>
        ))}
        <Button variant="outline" disabled={busy || row.active_version === 0 || active === null} onClick={() => void act(() => api.resetCamera(gateId, cameraId, { note: "" }), "Reset saved as a new version. The gate is applying it.")}>
          Reset to v0 (as found)
        </Button>
        {active && changes.length > 0 && (
          <Button variant="ghost" onClick={() => setDraft(toDraft(active))}>
            Discard edits
          </Button>
        )}
      </div>

      <h3 className="text-sm font-medium">Versions</h3>
      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Version</TableHead>
              <TableHead>State</TableHead>
              <TableHead>When</TableHead>
              <TableHead>By</TableHead>
              <TableHead>Note</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {detail.versions.map((v) => (
              <TableRow key={v.version}>
                <TableCell className="font-medium">
                  v{v.version}
                  {v.version === row.active_version && <Badge className="ml-2">On the camera</Badge>}
                </TableCell>
                <TableCell>
                  {stateLabel(v)}
                  {v.error && <span className="ml-2 text-xs text-destructive">{v.error}</span>}
                </TableCell>
                <TableCell>{clock(v.applied_at ?? v.created_at)}</TableCell>
                <TableCell>{v.created_by}</TableCell>
                <TableCell>{v.note || (v.copied_from ? `Copied from ${v.copied_from.camera_id} v${v.copied_from.version}` : "")}</TableCell>
                <TableCell className="space-x-2 text-right">
                  <Button size="sm" variant="ghost" onClick={() => setDraft(toDraft(v.values))}>
                    Use these values
                  </Button>
                  {v.state === "applied" && (
                    <Button size="sm" variant="ghost" onClick={() => setCopying(v)}>
                      Copy to other cameras
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      <CameraSchedule key={JSON.stringify(detail.schedule)} gate={gateId} camera={cameraId} detail={detail} onSaved={setDetail} />

      {copying && (
        <CopyVersion
          from={row}
          version={copying}
          onClose={() => setCopying(null)}
          onDone={(text) => {
            setCopying(null);
            setMessage(text);
          }}
        />
      )}
    </div>
  );
}
