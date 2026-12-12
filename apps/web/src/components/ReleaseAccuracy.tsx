import { useEffect, useState } from "react";
import type { ReleaseAccuracy as Accuracy } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

function rightText(checked: number, right: number): string {
  return checked === 0 ? "none checked" : `${right} of ${checked} (${Math.round((100 * right) / checked)}%)`;
}

/** How the checked captures went for each software release, and on each gate, so a new release can be judged. */
export function ReleaseAccuracy({ only }: { only?: string }) {
  const api = useApi();
  const [rows, setRows] = useState<Accuracy[]>([]);
  useEffect(() => {
    api.edgeStats(720).then((s) => setRows(s.releases), () => undefined);
  }, [api]);
  const shown = rows.filter((r) => (only === undefined ? r.release_version !== "" : r.release_version === only));
  if (shown.length === 0) return only === undefined ? null : <p className="text-sm text-muted-foreground">No vehicles read on this release yet.</p>;
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-medium">{only === undefined ? "How each release did, last 30 days" : "How the gates did, last 30 days"}</h2>
      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Release</TableHead>
              <TableHead className="text-right">Vehicles</TableHead>
              <TableHead className="text-right">Checked</TableHead>
              <TableHead className="text-right">Read was right</TableHead>
              <TableHead className="text-right">Fixed</TableHead>
              <TableHead className="text-right">Not a front</TableHead>
              <TableHead className="text-right">Unreadable</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {shown.flatMap((row) => [
              <TableRow key={row.release_version}>
                <TableCell className="font-mono">{row.release_version}</TableCell>
                <TableCell className="text-right tabular-nums">{row.events}</TableCell>
                <TableCell className="text-right tabular-nums">{row.checked}</TableCell>
                <TableCell className="text-right tabular-nums">{rightText(row.checked, row.right)}</TableCell>
                <TableCell className="text-right tabular-nums">{row.corrected}</TableCell>
                <TableCell className="text-right tabular-nums">{row.not_front}</TableCell>
                <TableCell className="text-right tabular-nums">{row.unreadable}</TableCell>
              </TableRow>,
              ...(row.by_device.length > 1
                ? row.by_device.map((d) => (
                    <TableRow key={`${row.release_version}/${d.device_id}`} className="text-muted-foreground">
                      <TableCell className="pl-6 text-xs">on {d.device_id}</TableCell>
                      <TableCell className="text-right text-xs tabular-nums">{d.events}</TableCell>
                      <TableCell className="text-right text-xs tabular-nums">{d.checked}</TableCell>
                      <TableCell className="text-right text-xs tabular-nums">{rightText(d.checked, d.right)}</TableCell>
                      <TableCell colSpan={3} />
                    </TableRow>
                  ))
                : []),
            ])}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}
