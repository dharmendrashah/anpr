import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import type { CameraRow } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { STATUS } from "../lib/cameras";
import { ago } from "../lib/time";

const REFRESH_MS = 10000;

export function Cameras() {
  const api = useApi();
  const [rows, setRows] = useState<CameraRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setRows((await api.cameras()).items);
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

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground" aria-live="polite">
        {rows === null ? "Loading the cameras" : rows.length === 0 ? "No cameras yet." : "The picture settings of each gate camera. Changes are made by the gate and checked on the camera."}
      </p>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {rows === null && !error && <Skeleton className="h-24 w-full" />}
      {rows !== null && rows.length > 0 && (
        <div className="overflow-x-auto rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Camera</TableHead>
                <TableHead>Gate</TableHead>
                <TableHead>Version</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Last change</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((row) => {
                const status = STATUS[row.status] ?? { label: row.status, tone: "secondary" as const };
                return (
                  <TableRow key={`${row.device_id}/${row.camera_id}`}>
                    <TableCell>
                      <Link className="font-medium underline-offset-4 hover:underline" to={`/cameras/${row.device_id}/${row.camera_id}`}>
                        {row.camera_id}
                      </Link>
                    </TableCell>
                    <TableCell>{row.gate}</TableCell>
                    <TableCell>{row.active_version === null ? "Not read yet" : `v${row.active_version}`}</TableCell>
                    <TableCell>
                      <Badge variant={status.tone}>{status.label}</Badge>
                      {row.last_error && <span className="ml-2 text-xs text-muted-foreground">{row.last_error}</span>}
                    </TableCell>
                    <TableCell>{row.last_change_at ? `${ago(row.last_change_at)}${row.last_change_by ? ` by ${row.last_change_by}` : ""}` : "None"}</TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  );
}
