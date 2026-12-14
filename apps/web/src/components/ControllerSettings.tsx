import { useState, type FormEvent } from "react";
import type { DeviceView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableRow } from "@/components/ui/table";

export function ControllerSettings({ device, onChanged }: { device: DeviceView; onChanged: () => void }) {
  const api = useApi();
  const saved = device.controller;
  const [enabled, setEnabled] = useState(saved?.enabled ?? false);
  const [url, setUrl] = useState(saved?.url ?? "");
  const [side, setSide] = useState<"LEFT" | "RIGHT">(saved?.side ?? "LEFT");
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setDone(false);
    try {
      await api.saveController(device.id, { enabled, url: url.trim(), side, token: token.trim() === "" ? null : token.trim() });
      setToken("");
      setDone(true);
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <form onSubmit={(event) => void save(event)} className="space-y-2">
      <h3 className="text-sm font-medium">Hardware controller</h3>
      <p className="text-xs text-muted-foreground">
        When the backend confirms a plate, the gate hands the vehicle to this controller. The gate picks up a change within a minute.
      </p>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {done && (
        <Alert role="status">
          <AlertDescription>Saved.</AlertDescription>
        </Alert>
      )}
      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableBody>
            <TableRow>
              <TableCell className="w-48 text-muted-foreground">Hand over</TableCell>
              <TableCell>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
                  On
                </label>
              </TableCell>
            </TableRow>
            <TableRow>
              <TableCell className="text-muted-foreground">Address</TableCell>
              <TableCell>
                <Input aria-label="Controller address" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="http://172.19.22.11:8080" />
              </TableCell>
            </TableRow>
            <TableRow>
              <TableCell className="text-muted-foreground">Token</TableCell>
              <TableCell>
                <Input
                  aria-label="Controller token"
                  type="password"
                  autoComplete="off"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  placeholder={saved ? "Saved. Leave empty to keep it." : "Paste the token"}
                />
              </TableCell>
            </TableRow>
            <TableRow>
              <TableCell className="text-muted-foreground">Vehicles arrive from</TableCell>
              <TableCell>
                <select
                  aria-label="Side"
                  className="h-9 rounded-md border bg-background px-2 text-sm"
                  value={side}
                  onChange={(e) => setSide(e.target.value === "RIGHT" ? "RIGHT" : "LEFT")}
                >
                  <option value="LEFT">Left</option>
                  <option value="RIGHT">Right</option>
                </select>
              </TableCell>
            </TableRow>
            <TableRow>
              <TableCell className="text-muted-foreground">Last hand-over</TableCell>
              <TableCell>{device.handover_status ?? "None yet"}</TableCell>
            </TableRow>
          </TableBody>
        </Table>
      </div>
      <Button type="submit" variant="outline" disabled={url.trim() === ""}>
        Save controller
      </Button>
    </form>
  );
}
