import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { Plus } from "lucide-react";
import type { DeviceHealth, DeviceStats, DeviceView } from "../api/types.gen";
import { DeviceHealthBadge } from "../components/DeviceHealthBadge";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { byAttention, fleetRows, summarise, type FleetRow } from "../lib/fleet";
import { percent } from "../lib/captures";
import { checkLink } from "../lib/check";
import { ago } from "../lib/time";

const REFRESH_MS = 15000;

const STATUS: Record<FleetRow["status"], { label: string; variant: "default" | "secondary" | "destructive" }> = {
  online: { label: "Online", variant: "default" },
  offline: { label: "Offline", variant: "secondary" },
  disabled: { label: "Disabled", variant: "destructive" },
};

export function Fleet() {
  const api = useApi();
  const [devices, setDevices] = useState<DeviceView[] | null>(null);
  const [stats, setStats] = useState<DeviceStats[]>([]);
  const [health, setHealth] = useState<Map<string, DeviceHealth>>(new Map());
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      // the health column is extra: a gate list without it is still useful
      const [d, s, h] = await Promise.all([api.edgeDevices(), api.edgeStats(24), api.agentHealth().catch(() => null)]);
      setDevices(d.items);
      setStats(s.devices);
      setHealth(new Map((h?.items ?? []).map((item) => [item.device_id, item])));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "something went wrong");
    }
  }, [api]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const rows = devices ? byAttention(fleetRows(devices, stats)) : [];
  const summary = summarise(rows);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {devices === null
            ? "Loading the gates"
            : devices.length === 0
              ? "No gates yet."
              : `${summary.gates} gate${summary.gates === 1 ? "" : "s"}, ${summary.online} online. ${summary.needsLook === 0 ? "Nothing needs a look." : `${summary.needsLook} capture${summary.needsLook === 1 ? "" : "s"} need a look.`}`}
        </p>
        <div className="flex gap-2">
          {summary.needsLook > 0 && (
            <Button asChild size="sm">
              <Link to={checkLink("gate", { view: "needs-look" })}>Open the queue</Link>
            </Button>
          )}
          <Button asChild size="sm" variant="outline">
            <Link to="/gates/new">
              <Plus />
              Add a gate
            </Link>
          </Button>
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
              <TableHead>Gate</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Health</TableHead>
              <TableHead className="text-right">Needs a look</TableHead>
              <TableHead className="hidden text-right sm:table-cell">Vehicles, 24 h</TableHead>
              <TableHead className="hidden text-right md:table-cell">Read</TableHead>
              <TableHead className="hidden md:table-cell">Last vehicle</TableHead>
              <TableHead className="hidden lg:table-cell">Models</TableHead>
              <TableHead className="hidden lg:table-cell">Software</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {devices === null &&
              Array.from({ length: 4 }, (_, i) => (
                <TableRow key={i}>
                  <TableCell colSpan={9}>
                    <Skeleton className="h-8 w-full" />
                  </TableCell>
                </TableRow>
              ))}
            {devices !== null && rows.length === 0 && (
              <TableRow>
                <TableCell colSpan={9} className="py-10 text-center text-sm text-muted-foreground">
                  No gates yet. Add the first one, then run the installer on the gate machine.
                </TableCell>
              </TableRow>
            )}
            {rows.map((row) => (
              <GateRow key={row.device.id} row={row} health={health.get(row.device.id)} />
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}

function GateRow({ row, health }: { row: FleetRow; health: DeviceHealth | undefined }) {
  const { device, stats, status } = row;
  const needs = stats?.needs_look ?? 0;
  return (
    <TableRow>
      <TableCell>
        <Link to={`/gates/${encodeURIComponent(device.id)}`} className="font-medium hover:underline focus-visible:outline-2">
          {device.name || device.gate}
        </Link>
        <div className="text-xs text-muted-foreground">{device.id}</div>
      </TableCell>
      <TableCell>
        <Badge variant={STATUS[status].variant}>{STATUS[status].label}</Badge>
        {row.cameraProblems.map((problem) => (
          <div key={problem} className="mt-1 text-xs text-destructive">
            {problem}
          </div>
        ))}
      </TableCell>
      <TableCell>
        {health && row.status !== "disabled" ? (
          <>
            <DeviceHealthBadge health={health.health} />
            {health.health.reasons.slice(0, 2).map((reason) => (
              <div key={reason.text} className="mt-1 text-xs text-muted-foreground">
                {reason.text}
              </div>
            ))}
          </>
        ) : null}
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {needs > 0 ? (
          <Link to={`/gates/${encodeURIComponent(device.id)}/captures`} className="font-semibold text-destructive hover:underline">
            {needs}
          </Link>
        ) : (
          <span className="text-muted-foreground">0</span>
        )}
      </TableCell>
      <TableCell className="hidden text-right tabular-nums sm:table-cell">{stats?.events ?? 0}</TableCell>
      <TableCell className="hidden text-right tabular-nums md:table-cell">{row.readShare === null ? "" : percent(row.readShare)}</TableCell>
      <TableCell className="hidden text-sm md:table-cell">{ago(stats?.last_event_at ?? null)}</TableCell>
      <TableCell className="hidden text-sm lg:table-cell">
        {device.release_version ?? ""}
        {device.up_to_date === false && (
          <Badge variant="destructive" className="ml-2">
            Behind
          </Badge>
        )}
      </TableCell>
      <TableCell className="hidden text-sm lg:table-cell">{device.software_version ?? ""}</TableCell>
    </TableRow>
  );
}
