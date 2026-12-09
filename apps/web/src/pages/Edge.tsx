import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Copy, KeyRound, Power, RadioTower } from "lucide-react";
import type { DeviceStats, DeviceView, EdgeDecision, EdgeStats, EventView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { VehicleDetail } from "../components/VehicleDetail";
import { backendResult, formatMs } from "../lib/edge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

const FILTERS: { value: EdgeDecision | "all"; label: string }[] = [
  { value: "all", label: "All" },
  { value: "read", label: "Read" },
  { value: "held", label: "Held" },
  { value: "no_plate", label: "No plate" },
];

const DECISION_TEXT: Record<EdgeDecision, string> = {
  read: "Read",
  held: "Held for review",
  no_plate: "No plate",
};

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

export function percent(value: number | null): string {
  return value === null ? "–" : `${Math.round(value * 100)}%`;
}

export function whenText(iso: string | null): string {
  return iso === null ? "never" : new Date(iso).toLocaleString();
}

function DeviceCard({
  device,
  onChanged,
  onToken,
}: {
  device: DeviceView;
  onChanged: () => void;
  onToken: (device: string, token: string) => void;
}) {
  const api = useApi();
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (action: () => Promise<void>) => {
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(message(e));
    }
  };
  const cameras = Object.entries(device.camera_status);
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-base">{device.name || device.id}</CardTitle>
          {!device.enabled ? (
            <Badge variant="destructive">Disabled</Badge>
          ) : device.online ? (
            <Badge>Online</Badge>
          ) : (
            <Badge variant="secondary">Offline</Badge>
          )}
        </div>
        <CardDescription>
          Gate {device.gate} · id {device.id}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          <dt className="text-muted-foreground">Last heard</dt>
          <dd>{whenText(device.last_seen_at)}</dd>
          <dt className="text-muted-foreground">Software</dt>
          <dd>{device.software_version ?? "–"}</dd>
          <dt className="text-muted-foreground">Model release</dt>
          <dd className="flex flex-wrap items-center gap-2">
            {device.release_version ?? "–"}
            {device.up_to_date === false && <Badge variant="destructive">Behind</Badge>}
          </dd>
          {device.update_status && (
            <>
              <dt className="text-muted-foreground">Update</dt>
              <dd>{device.update_status}</dd>
            </>
          )}
          <dt className="text-muted-foreground">Waiting to send</dt>
          <dd>{device.queue_depth ?? "–"}</dd>
          {Object.entries(device.models).map(([task, id]) => (
            <div key={task} className="contents">
              <dt className="text-muted-foreground">{task}</dt>
              <dd className="break-all font-mono text-xs">{id}</dd>
            </div>
          ))}
        </dl>
        {cameras.length > 0 && (
          <ul className="space-y-1">
            {cameras.map(([camera, status]) => (
              <li key={camera} className="flex items-center gap-2">
                <span className="font-medium">{camera}</span>
                <Badge variant={status === "ok" ? "secondary" : "destructive"}>{status}</Badge>
              </li>
            ))}
          </ul>
        )}
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              void run(async () => {
                await api.setDeviceEnabled(device.id, !device.enabled);
                onChanged();
              })
            }
          >
            <Power />
            {device.enabled ? "Disable" : "Enable"}
          </Button>
          {!confirming ? (
            <Button type="button" variant="outline" size="sm" onClick={() => setConfirming(true)}>
              <KeyRound />
              New token
            </Button>
          ) : (
            <Button
              type="button"
              variant="destructive"
              size="sm"
              onClick={() =>
                void run(async () => {
                  const created = await api.rotateDeviceToken(device.id);
                  setConfirming(false);
                  onToken(device.id, created.token);
                  onChanged();
                })
              }
            >
              Yes, the old token stops working
            </Button>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

function Register({ onCreated }: { onCreated: (device: string, token: string) => void }) {
  const api = useApi();
  const [id, setId] = useState("");
  const [gate, setGate] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    try {
      const created = await api.createDevice({ id: id.trim(), gate: gate.trim() });
      setId("");
      setGate("");
      onCreated(created.device.id, created.token);
    } catch (e) {
      setError(message(e));
    }
  };
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Add a gate device</CardTitle>
        <CardDescription>Gives the device its own secret token. It is shown once.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={(e) => void submit(e)} className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
          <div className="space-y-2">
            <Label htmlFor="device-id">Device id</Label>
            <Input id="device-id" value={id} onChange={(e) => setId(e.target.value)} placeholder="gate-wb1-in" />
          </div>
          <div className="space-y-2">
            <Label htmlFor="device-gate">Gate</Label>
            <Input id="device-gate" value={gate} onChange={(e) => setGate(e.target.value)} placeholder="WB01 in" />
          </div>
          <Button type="submit" disabled={!id.trim() || !gate.trim()}>
            Add device
          </Button>
        </form>
        {error && (
          <Alert variant="destructive" className="mt-3">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
      </CardContent>
    </Card>
  );
}

function StatsTable({ rows }: { rows: DeviceStats[] }) {
  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Gate</TableHead>
            <TableHead className="text-right">Vehicles</TableHead>
            <TableHead className="text-right">Read</TableHead>
            <TableHead className="text-right">Held</TableHead>
            <TableHead className="text-right">No plate</TableHead>
            <TableHead className="text-right">Avg. sureness</TableHead>
            <TableHead className="text-right">Shaky reads</TableHead>
            <TableHead className="text-right">Avg. time</TableHead>
            <TableHead className="text-right">Pictures missing</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.device_id}>
              <TableCell className="font-medium">{row.gate}</TableCell>
              <TableCell className="text-right">{row.events}</TableCell>
              <TableCell className="text-right">{row.read}</TableCell>
              <TableCell className="text-right">{row.held}</TableCell>
              <TableCell className="text-right">{row.no_plate}</TableCell>
              <TableCell className="text-right">{percent(row.mean_ocr_confidence)}</TableCell>
              <TableCell className="text-right">{row.shaky_reads}</TableCell>
              <TableCell className="text-right">{row.mean_latency_ms === null ? "–" : `${Math.round(row.mean_latency_ms)} ms`}</TableCell>
              <TableCell className="text-right">{row.unsent_pictures}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function TimingTable({ rows }: { rows: DeviceStats[] }) {
  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Gate</TableHead>
            <TableHead className="text-right">Vehicle front</TableHead>
            <TableHead className="text-right">Plate</TableHead>
            <TableHead className="text-right">Reading</TableHead>
            <TableHead className="text-right">Backend</TableHead>
            <TableHead className="text-right">Total (avg)</TableHead>
            <TableHead className="text-right">Slowest</TableHead>
            <TableHead className="text-right">Backend found</TableHead>
            <TableHead className="text-right">Backend: not found</TableHead>
            <TableHead className="text-right">Backend problems</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.device_id}>
              <TableCell className="font-medium">{row.gate}</TableCell>
              <TableCell className="text-right">{formatMs(row.mean_vehicle_ms === null ? null : Math.round(row.mean_vehicle_ms))}</TableCell>
              <TableCell className="text-right">{formatMs(row.mean_plate_ms === null ? null : Math.round(row.mean_plate_ms))}</TableCell>
              <TableCell className="text-right">{formatMs(row.mean_ocr_ms === null ? null : Math.round(row.mean_ocr_ms))}</TableCell>
              <TableCell className="text-right">{formatMs(row.mean_backend_ms === null ? null : Math.round(row.mean_backend_ms))}</TableCell>
              <TableCell className="text-right font-medium">{formatMs(row.mean_total_ms === null ? null : Math.round(row.mean_total_ms))}</TableCell>
              <TableCell className="text-right">{formatMs(row.slowest_total_ms)}</TableCell>
              <TableCell className="text-right">{row.verified}</TableCell>
              <TableCell className="text-right">{row.not_found}</TableCell>
              <TableCell className="text-right">{row.backend_problems}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

function EventCard({ event, onOpen }: { event: EventView; onOpen: (event: EventView) => void }) {
  const backend = event.verification ? backendResult(event.verification) : null;
  return (
    <Card className="overflow-hidden">
      <button type="button" onClick={() => onOpen(event)} className="block w-full text-left focus-visible:outline-2 focus-visible:outline-ring" aria-label={`Open details of ${event.digits ?? "vehicle"} at ${event.gate}`}>
      {event.image_url ? (
        <img src={event.image_url} alt={`Vehicle at ${event.gate}`} loading="lazy" className="aspect-video w-full object-cover" />
      ) : (
        <div className="flex aspect-video items-center justify-center bg-muted text-xs text-muted-foreground">Picture not received yet</div>
      )}
      <CardContent className="space-y-1 p-3 text-sm">
        <div className="flex items-center justify-between gap-2">
          <span className="font-mono text-base font-semibold">{event.digits ? `${event.digits}${event.letters ?? ""}` : "–"}</span>
          <Badge variant={event.decision === "read" ? "default" : event.decision === "held" ? "secondary" : "outline"}>{DECISION_TEXT[event.decision]}</Badge>
        </div>
        <p className="text-muted-foreground">
          {event.gate} · {event.camera_id}
        </p>
        <p className="text-muted-foreground">
          {whenText(event.captured_at)}
          {event.ocr_confidence !== null && ` · ${percent(event.ocr_confidence)} sure`}
          {event.frames_seen > 1 && ` · ${event.agreeing_frames} of ${event.frames_seen} frames agree`}
        </p>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground">
          <span>Total {formatMs(event.timings?.total_ms)}</span>
          {event.timings && (
            <span className="text-xs">
              vehicle {formatMs(event.timings.vehicle_ms)} · plate {formatMs(event.timings.plate_ms)} · read {formatMs(event.timings.ocr_ms)} · backend {formatMs(event.timings.backend_ms)}
            </span>
          )}
        </p>
        {backend && event.verification?.status !== "skipped" && (
          <p className={backend.tone === "good" ? "text-emerald-700" : backend.tone === "warn" ? "text-amber-700" : "text-destructive"}>Backend: {backend.result}</p>
        )}
      </CardContent>
      </button>
    </Card>
  );
}

export function Edge() {
  const api = useApi();
  const [devices, setDevices] = useState<DeviceView[]>([]);
  const [stats, setStats] = useState<EdgeStats | null>(null);
  const [events, setEvents] = useState<EventView[]>([]);
  const [filter, setFilter] = useState<EdgeDecision | "all">("all");
  const [error, setError] = useState<string | null>(null);
  const [secret, setSecret] = useState<{ device: string; token: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [open, setOpen] = useState<EventView | null>(null);

  const load = useCallback(async () => {
    try {
      const [d, s, e] = await Promise.all([
        api.edgeDevices(),
        api.edgeStats(),
        api.edgeEvents({ limit: 24, ...(filter === "all" ? {} : { decision: filter }) }),
      ]);
      setDevices(d.items);
      setStats(s);
      setEvents(e.items);
      setError(null);
    } catch (e) {
      setError(message(e));
    }
  }, [api, filter]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 15000);
    return () => clearInterval(timer);
  }, [load]);

  const shown = (device: string, token: string) => {
    setCopied(false);
    setSecret({ device, token });
  };

  return (
    <div className="space-y-6">
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {secret && (
        <Alert>
          <KeyRound />
          <AlertTitle>Token for {secret.device}</AlertTitle>
          <AlertDescription className="space-y-2">
            <p>Copy it now. It is not shown again. Put it in the device&apos;s edge.env as ANPR_EDGE_TOKEN.</p>
            <div className="flex items-center gap-2">
              <code className="min-w-0 flex-1 break-all rounded bg-muted px-2 py-1 text-xs">{secret.token}</code>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  void navigator.clipboard.writeText(secret.token).then(() => setCopied(true));
                }}
              >
                <Copy />
                {copied ? "Copied" : "Copy"}
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => setSecret(null)}>
                Done
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      )}

      <section className="space-y-3">
        <h2 className="flex items-center gap-2 text-sm font-medium">
          <RadioTower className="size-4" />
          Gate devices
        </h2>
        {devices.length === 0 ? (
          <p className="text-sm text-muted-foreground">No gate devices yet. Add the first one below.</p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {devices.map((device) => (
              <DeviceCard key={device.id} device={device} onChanged={() => void load()} onToken={shown} />
            ))}
          </div>
        )}
        <Register
          onCreated={(device, token) => {
            shown(device, token);
            void load();
          }}
        />
      </section>

      {stats && stats.devices.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-sm font-medium">How each gate is doing (last {stats.hours} hours)</h2>
          <Card>
            <CardContent className="p-0">
              <StatsTable rows={stats.devices} />
            </CardContent>
          </Card>
          <h2 className="pt-2 text-sm font-medium">How long each step takes, and what the backend said</h2>
          <Card>
            <CardContent className="p-0">
              <TimingTable rows={stats.devices} />
            </CardContent>
          </Card>
        </section>
      )}

      <section className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="mr-auto text-sm font-medium">Recent vehicles</h2>
          {FILTERS.map((item) => (
            <Button
              key={item.value}
              type="button"
              size="sm"
              variant={filter === item.value ? "default" : "outline"}
              aria-pressed={filter === item.value}
              onClick={() => setFilter(item.value)}
            >
              {item.label}
            </Button>
          ))}
        </div>
        {events.length === 0 ? (
          <p className="text-sm text-muted-foreground">No vehicles reported in this time.</p>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {events.map((event) => (
              <EventCard key={event.id} event={event} onOpen={setOpen} />
            ))}
          </div>
        )}
      </section>
      <VehicleDetail event={open} onClose={() => setOpen(null)} />
    </div>
  );
}
