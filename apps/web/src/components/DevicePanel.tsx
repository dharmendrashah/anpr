import { useCallback, useEffect, useState } from "react";
import type { AgentDetail } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { DeviceHealthBadge } from "./DeviceHealthBadge";
import { FigureTable } from "./FigureTable";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { networkRows, resourceRows, softwareRows, systemRows } from "../lib/agent";
import { ago } from "../lib/time";

const REFRESH_MS = 15000;

/** The gate machine as its agent last reported it, and the health worked out from it. */
export function DevicePanel({ deviceId }: { deviceId: string }) {
  const api = useApi();
  const [detail, setDetail] = useState<AgentDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setDetail(await api.agentDevice(deviceId));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "something went wrong");
    }
  }, [api, deviceId]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  if (error) {
    return (
      <Alert variant="destructive">
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (detail === null) return <Skeleton className="h-40 w-full" />;
  const { health, record } = detail;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <DeviceHealthBadge health={health} />
        {record && <span className="text-sm text-muted-foreground">Last report {ago(record.received_at)}</span>}
      </div>

      {health.reasons.length > 0 && (
        <div className="overflow-x-auto rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-28">Level</TableHead>
                <TableHead>What is wrong</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {health.reasons.map((reason) => (
                <TableRow key={reason.text}>
                  <TableCell className={reason.level === "red" ? "font-medium text-destructive" : ""}>{reason.level === "red" ? "Red" : "Amber"}</TableCell>
                  <TableCell>{reason.text}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}

      {record === null ? (
        <p className="text-sm text-muted-foreground">
          The device agent has not reported for this gate. Until it is installed, only what the gate software sends is judged.
        </p>
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-2">
            <FigureTable title="System" rows={systemRows(record.report)} />
            <FigureTable title="Memory, disk and processor" rows={resourceRows(record.report)} />
            <FigureTable title="Network" rows={networkRows(record)} />
            <FigureTable title="Gate software" rows={softwareRows(record.report)} />
          </div>
          {record.report.interfaces.length > 0 && (
            <div className="overflow-x-auto rounded-md border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Interface</TableHead>
                    <TableHead>Link</TableHead>
                    <TableHead>Addresses</TableHead>
                    <TableHead className="hidden sm:table-cell">MAC</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {record.report.interfaces.map((net) => (
                    <TableRow key={net.name}>
                      <TableCell>{net.name}</TableCell>
                      <TableCell>{net.up ? "up" : "down"}</TableCell>
                      <TableCell>{net.addresses.join(", ")}</TableCell>
                      <TableCell className="hidden font-mono text-xs sm:table-cell">{net.mac ?? ""}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
