import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, NavLink, useParams } from "react-router";
import { KeyRound, Power } from "lucide-react";
import type { DeviceStats, DeviceView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Filter } from "../components/Filter";
import { SiteSettings } from "../components/SiteSettings";
import { TokenNotice } from "../components/TokenNotice";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { CaptureList } from "./CaptureList";
import { formatMs } from "../lib/edge";
import { MIN_PLATE_PX, percent } from "../lib/captures";
import { ago, clock } from "../lib/time";
import { oneOf, useQueryState } from "../lib/urlState";

const TABS = [
  { path: "captures", label: "Captures" },
  { path: "performance", label: "Performance" },
  { path: "settings", label: "Settings" },
] as const;
type Tab = (typeof TABS)[number]["path"];

const PERFORMANCE_DEFAULTS = { hours: "24" };
const PERFORMANCE_WINDOWS = [
  { value: "6", label: "Last 6 hours" },
  { value: "24", label: "Last 24 hours" },
  { value: "72", label: "Last 3 days" },
  { value: "168", label: "Last 7 days" },
  { value: "720", label: "Last 30 days" },
];

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

export function GateDetail() {
  const api = useApi();
  const { gateId = "", tab: tabParam } = useParams();
  const tab = oneOf(tabParam ?? "captures", TABS.map((t) => t.path), "captures") as Tab;
  const [device, setDevice] = useState<DeviceView | null | undefined>(undefined);
  const [secret, setSecret] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const { items } = await api.edgeDevices();
      setDevice(items.find((d) => d.id === gateId) ?? null);
    } catch {
      setDevice((current) => current ?? null);
    }
  }, [api, gateId]);
  useEffect(() => {
    void load();
  }, [load]);

  if (device === undefined) return <Skeleton className="h-24 w-full" />;
  if (device === null) {
    return (
      <p className="text-sm text-muted-foreground">
        There is no gate called {gateId}. <Link to="/gates" className="underline">Back to the gates</Link>
      </p>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold">{device.name || device.gate}</h2>
        {!device.enabled ? <Badge variant="destructive">Disabled</Badge> : device.online ? <Badge>Online</Badge> : <Badge variant="secondary">Offline</Badge>}
        <span className="text-sm text-muted-foreground">
          {device.id} · last heard {ago(device.last_seen_at)}
        </span>
      </div>

      {secret && <TokenNotice device={device.id} token={secret} onDone={() => setSecret(null)} />}

      <nav aria-label="Gate pages" className="flex gap-1 border-b">
        {TABS.map((item) => (
          <NavLink
            key={item.path}
            to={`/gates/${encodeURIComponent(device.id)}/${item.path}`}
            className={({ isActive }) => `-mb-px border-b-2 px-3 py-2 text-sm ${isActive || (item.path === "captures" && tabParam === undefined) ? "border-primary font-medium" : "border-transparent text-muted-foreground hover:text-foreground"}`}
          >
            {item.label}
          </NavLink>
        ))}
      </nav>

      {tab === "captures" && <CaptureList fixedDevice={device.id} />}
      {tab === "performance" && <Performance deviceId={device.id} />}
      {tab === "settings" && <Settings device={device} onChanged={() => void load()} onSecret={setSecret} />}
    </div>
  );
}

function Performance({ deviceId }: { deviceId: string }) {
  const api = useApi();
  const [values, setQuery] = useQueryState(PERFORMANCE_DEFAULTS);
  const hours = oneOf(values.hours, PERFORMANCE_WINDOWS.map((w) => w.value), "24");
  const [row, setRow] = useState<DeviceStats | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.edgeStats(Number(hours)).then(
      (s) => {
        setRow(s.devices.find((d) => d.device_id === deviceId) ?? null);
        setError(null);
      },
      (e: unknown) => setError(message(e)),
    );
  }, [api, deviceId, hours]);

  const ms = (value: number | null) => formatMs(value === null ? null : Math.round(value));
  const rows: [string, string][] = row
    ? [
        ["Vehicles", String(row.events)],
        ["Read", String(row.read)],
        ["Unsure", String(row.held)],
        ["No plate found", String(row.no_plate)],
        ["Average sureness", percent(row.mean_ocr_confidence)],
        ["Shaky reads", String(row.shaky_reads)],
        ["Need a look", String(row.needs_look)],
        ["Checked by a person", String(row.checked)],
        ["Right, of those checked", row.checked === 0 ? "none checked" : `${row.right} of ${row.checked}`],
        ["Pictures not received", String(row.unsent_pictures)],
        ["Plate width, middle", row.median_plate_width_px === null ? "unknown" : `${row.median_plate_width_px} px`],
      ]
    : [];
  const timing: [string, string][] = row
    ? [
        ["Vehicle front", ms(row.mean_vehicle_ms)],
        ["Number plate", ms(row.mean_plate_ms)],
        ["Plate reading", ms(row.mean_ocr_ms)],
        ["Backend check", ms(row.mean_backend_ms)],
        ["Total, average", ms(row.mean_total_ms)],
        ["Total, slowest", formatMs(row.slowest_total_ms)],
      ]
    : [];
  const backend: [string, string][] = row ? [["Vehicle found", String(row.verified)], ["No vehicle found", String(row.not_found)], ["No answer or refused", String(row.backend_problems)]] : [];

  return (
    <div className="space-y-4">
      <Filter label="Time" value={hours} onChange={(h) => setQuery({ hours: h })} options={PERFORMANCE_WINDOWS} />
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {row === undefined && !error && <Skeleton className="h-40 w-full" />}
      {row === null && <p className="text-sm text-muted-foreground">This gate has reported nothing in this time.</p>}
      {row && (
        <div className="grid gap-4 lg:grid-cols-3">
          <FigureTable title="Vehicles" rows={rows} />
          <FigureTable title="Where the time goes" rows={timing} note="Per vehicle, on the best frame. It leaves out the wait for the vehicle to drive through." />
          <FigureTable title="What the backend said" rows={backend} />
        </div>
      )}
      {row && row.median_plate_width_px !== null && row.median_plate_width_px < MIN_PLATE_PX && (
        <Alert>
          <AlertDescription>The middle plate is {row.median_plate_width_px} px wide. Under {MIN_PLATE_PX} px the letters are hard to read, whatever the picture settings.</AlertDescription>
        </Alert>
      )}
      {row && row.by_version.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-medium">By camera settings version</h3>
          <div className="overflow-x-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Camera</TableHead>
                  <TableHead>Version</TableHead>
                  <TableHead className="text-right">Vehicles</TableHead>
                  <TableHead className="text-right">Average sureness</TableHead>
                  <TableHead className="text-right">Plate width, middle</TableHead>
                  <TableHead className="text-right">Right, of those checked</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {row.by_version.map((v) => (
                  <TableRow key={`${v.camera_id}/${v.settings_version}`}>
                    <TableCell>{v.camera_id}</TableCell>
                    <TableCell>{v.settings_version === null ? "Not known" : `v${v.settings_version}`}</TableCell>
                    <TableCell className="text-right tabular-nums">{v.events}</TableCell>
                    <TableCell className="text-right tabular-nums">{percent(v.mean_ocr_confidence)}</TableCell>
                    <TableCell className="text-right tabular-nums">{v.median_plate_width_px === null ? "unknown" : `${v.median_plate_width_px} px`}</TableCell>
                    <TableCell className="text-right tabular-nums">{v.checked === 0 ? "none checked" : `${v.right} of ${v.checked}`}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </div>
      )}
    </div>
  );
}

function FigureTable({ title, rows, note }: { title: string; rows: [string, string][]; note?: string }) {
  return (
    <div className="space-y-2">
      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{title}</TableHead>
              <TableHead className="text-right"> </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map(([name, value]) => (
              <TableRow key={name}>
                <TableCell>{name}</TableCell>
                <TableCell className="text-right tabular-nums">{value}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </div>
  );
}

function Settings({ device, onChanged, onSecret }: { device: DeviceView; onChanged: () => void; onSecret: (token: string) => void }) {
  const api = useApi();
  const [gate, setGate] = useState(device.gate);
  const [name, setName] = useState(device.name);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);

  const run = async (action: () => Promise<void>) => {
    setError(null);
    setNotice(null);
    try {
      await action();
    } catch (e) {
      setError(message(e));
    }
  };
  const save = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      await api.updateDevice(device.id, { gate: gate.trim(), name: name.trim() });
      setNotice("Saved.");
      onChanged();
    });
  };
  const cameras = Object.entries(device.camera_status);
  const [folders, setFolders] = useState<Record<string, string>>(() =>
    Object.fromEntries(Object.entries(device.video).map(([camera, source]) => [camera, source.folder])),
  );
  const cameraIds = [...new Set([...Object.keys(device.camera_status), ...Object.keys(device.video)])];
  const saveFolders = (event: FormEvent) => {
    event.preventDefault();
    void run(async () => {
      const video = Object.fromEntries(
        Object.entries(folders)
          .filter(([, folder]) => folder.trim() !== "")
          .map(([camera, folder]) => [camera, { folder: folder.trim(), nudge_seconds: device.video[camera]?.nudge_seconds ?? 0 }]),
      );
      await api.updateDevice(device.id, { video });
      setNotice("Saved.");
      onChanged();
    });
  };

  return (
    <div className="max-w-3xl space-y-6">
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {notice && (
        <Alert role="status">
          <AlertDescription>{notice}</AlertDescription>
        </Alert>
      )}

      <form onSubmit={save} className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
        <div className="space-y-2">
          <Label htmlFor="gate-label">Gate label</Label>
          <Input id="gate-label" value={gate} onChange={(e) => setGate(e.target.value)} />
        </div>
        <div className="space-y-2">
          <Label htmlFor="gate-name">Display name</Label>
          <Input id="gate-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Weighbridge 2, left lane" />
        </div>
        <Button type="submit" disabled={!gate.trim() || (gate === device.gate && name === device.name)}>
          Save
        </Button>
      </form>

      {cameraIds.length > 0 && (
        <form onSubmit={saveFolders} className="space-y-2">
          <h3 className="text-sm font-medium">Where each camera's video is kept</h3>
          <p className="text-xs text-muted-foreground">The folder in the recordings bucket, like wb02/172.19.22.16.</p>
          {cameraIds.map((camera) => (
            <div key={camera} className="grid items-center gap-2 sm:grid-cols-[10rem_1fr]">
              <Label htmlFor={`folder-${camera}`}>Video folder, {camera}</Label>
              <Input id={`folder-${camera}`} value={folders[camera] ?? ""} onChange={(e) => setFolders({ ...folders, [camera]: e.target.value })} placeholder="wb02/172.19.22.16" />
            </div>
          ))}
          <Button type="submit" variant="outline">
            Save video folders
          </Button>
        </form>
      )}

      <SiteSettings device={device} onChanged={onChanged} />

      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableBody>
            <Fact label="Device id" value={device.id} />
            <Fact label="Last heard" value={device.last_seen_at ? clock(device.last_seen_at) : "never"} />
            <Fact label="Software" value={device.software_version ?? "unknown"} />
            <Fact label="Model release" value={`${device.release_version ?? "none"}${device.up_to_date === false ? " (behind)" : ""}`} />
            {device.update_status && <Fact label="Last update" value={device.update_status} />}
            {Object.entries(device.models).map(([task, id]) => (
              <Fact key={task} label={task} value={id} mono />
            ))}
            <Fact label="Waiting to send" value={String(device.queue_depth ?? 0)} />
            {cameras.map(([camera, status]) => (
              <Fact key={camera} label={`Camera ${camera}`} value={status} />
            ))}
          </TableBody>
        </Table>
      </div>

      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" onClick={() => void run(async () => { await api.setDeviceEnabled(device.id, !device.enabled); onChanged(); })}>
          <Power />
          {device.enabled ? "Disable this gate" : "Enable this gate"}
        </Button>
        {confirming ? (
          <Button type="button" variant="destructive" onClick={() => void run(async () => { const made = await api.rotateDeviceToken(device.id); setConfirming(false); onSecret(made.token); onChanged(); })}>
            Yes, the old token stops working
          </Button>
        ) : (
          <Button type="button" variant="outline" onClick={() => setConfirming(true)}>
            <KeyRound />
            New token
          </Button>
        )}
      </div>
    </div>
  );
}

function Fact({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <TableRow>
      <TableCell className="w-48 text-muted-foreground">{label}</TableCell>
      <TableCell className={mono ? "break-all font-mono text-xs" : ""}>{value}</TableCell>
    </TableRow>
  );
}
