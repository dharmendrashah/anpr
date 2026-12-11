import { useCallback, useEffect, useState } from "react";
import type { Command } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { PRESETS, describe, isOpen, statusLabel } from "../lib/console";
import { clock } from "../lib/time";
import { useQueryState } from "../lib/urlState";

const DEFAULTS = { open: "" };
const REFRESH_MS = 3000;

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

/** Send a fixed job or a read-only line to the gate machine and read what came back. Asking for the
 *  list every few seconds is also what tells the agent to call the hub often while this is open. */
export function ConsolePanel({ deviceId }: { deviceId: string }) {
  const api = useApi();
  const [values, setQuery] = useQueryState(DEFAULTS);
  const [items, setItems] = useState<Command[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [choice, setChoice] = useState("0");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setItems((await api.commands(deviceId)).items);
      setError(null);
    } catch (e) {
      setError(message(e));
    }
  }, [api, deviceId]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  const preset = PRESETS[Number(choice)];
  const waiting = (items ?? []).some(isOpen);

  const send = async () => {
    if (!preset) return;
    if (preset.confirm && !window.confirm(preset.confirm)) return;
    setBusy(true);
    try {
      const made = await api.queueCommand(deviceId, preset.body);
      setQuery({ open: made.id });
      setError(null);
      await load();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const cancel = async (id: string) => {
    try {
      await api.cancelCommand(deviceId, id);
      await load();
    } catch (e) {
      setError(message(e));
    }
  };

  return (
    <section className="space-y-3" aria-labelledby="console-heading">
      <div>
        <h3 id="console-heading" className="text-base font-semibold">
          Console
        </h3>
        <p className="text-sm text-muted-foreground">
          One job at a time. The machine picks it up within a few seconds while this page is open, and a job it does not pick up in 10 minutes is dropped. Only the jobs in the list can be sent.
        </p>
      </div>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="What to do" value={choice} onChange={(e) => setChoice(e.target.value)} className="h-8 rounded-md border bg-background px-2 text-sm">
          {PRESETS.map((p, i) => (
            <option key={p.label} value={String(i)}>
              {p.label}
            </option>
          ))}
        </select>
        <Button size="sm" disabled={busy || waiting} onClick={() => void send()}>
          Send
        </Button>
        {waiting && <span className="text-sm text-muted-foreground">Wait for the current job to finish.</span>}
      </div>

      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Asked</TableHead>
              <TableHead>What</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Result</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items !== null && items.length === 0 && (
              <TableRow>
                <TableCell colSpan={4} className="py-6 text-center text-sm text-muted-foreground">
                  Nothing has been sent to this gate yet.
                </TableCell>
              </TableRow>
            )}
            {(items ?? []).map((c) => (
              <TableRow key={c.id}>
                <TableCell className="text-sm tabular-nums">{clock(c.created_at)}</TableCell>
                <TableCell className="text-sm">{describe(c)}</TableCell>
                <TableCell className="text-sm">{statusLabel(c.status)}</TableCell>
                <TableCell>
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" onClick={() => setQuery({ open: c.id })} aria-label={`Show the output of ${describe(c)}`}>
                      Show
                    </Button>
                    {c.status === "queued" && (
                      <Button size="sm" variant="outline" onClick={() => void cancel(c.id)} aria-label={`Cancel ${describe(c)}`}>
                        Cancel
                      </Button>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      <OutputDialog deviceId={deviceId} id={values.open} listed={items} onClose={() => setQuery({ open: "" })} />
    </section>
  );
}

function OutputDialog({ deviceId, id, listed, onClose }: { deviceId: string; id: string; listed: Command[] | null; onClose: () => void }) {
  const api = useApi();
  const fromList = listed?.find((c) => c.id === id);
  const [fetched, setFetched] = useState<Command | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    setFetched(null);
    setMissing(false);
    if (id === "" || listed === null || listed.some((c) => c.id === id)) return;
    let current = true;
    api.command(deviceId, id).then(
      (c) => current && setFetched(c),
      () => current && setMissing(true),
    );
    return () => {
      current = false;
    };
    // fetched only when the address names a command the latest list does not hold
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, deviceId, id, listed === null]);

  const command = fromList ?? fetched;
  return (
    <Dialog open={id !== ""} onOpenChange={(now) => !now && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-3xl" aria-describedby={undefined}>
        <DialogTitle>{command ? describe(command) : "Command"}</DialogTitle>
        <DialogDescription className="sr-only">What the gate machine answered.</DialogDescription>
        {missing && <p className="text-sm text-muted-foreground">There is no such command for this gate.</p>}
        {command && (
          <div className="space-y-2">
            <p className="text-sm text-muted-foreground">
              {statusLabel(command.status)}
              {command.exit_code !== null && ` · exit code ${command.exit_code}`}
              {command.kind === "run" && <> · <code>{command.text}</code></>}
            </p>
            {isOpen(command) && <p className="text-sm">The answer shows here as soon as the machine sends it.</p>}
            {command.output !== "" && <pre className="max-h-[60vh] overflow-auto rounded-md border bg-muted p-3 text-xs">{command.output}</pre>}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
