import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { GateUpdate, SoftwareView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { FOLLOW, LEAVE, choiceOf, newestFirst, publishProblem, stateLabel, targetBody } from "../lib/software";
import { ago } from "../lib/time";

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

/** Which gate software version each gate should run. Nothing moves until the owner saves a gate. */
export function Software() {
  const api = useApi();
  const [view, setView] = useState<SoftwareView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setView(await api.software());
      setError(null);
    } catch (e) {
      setError(message(e));
    }
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  const act = async (run: () => Promise<SoftwareView>) => {
    setBusy(true);
    try {
      setView(await run());
      setError(null);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const problem = version === "" || view === null ? null : publishProblem(version, view.versions);
  const publish = async (event: FormEvent) => {
    event.preventDefault();
    await act(() => api.publishSoftware({ version, note }));
    setVersion("");
    setNote("");
  };

  const versions = view ? newestFirst(view.versions) : [];
  return (
    <section className="space-y-3" aria-labelledby="software-heading">
      <div>
        <h2 id="software-heading" className="text-base font-semibold">
          Gate software
        </h2>
        <p className="text-sm text-muted-foreground">
          Publishing a version moves no gate. A gate changes only when you save a choice for it below, and its
          agent switches when no vehicle has passed for 5 minutes, then puts the old version back if the check fails.
        </p>
      </div>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <form onSubmit={publish} className="flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <Label htmlFor="software-version">Version to publish</Label>
          <Input id="software-version" value={version} onChange={(e) => setVersion(e.target.value)} placeholder="1.7.0" className="w-32" />
        </div>
        <div className="space-y-1">
          <Label htmlFor="software-note">Note</Label>
          <Input id="software-note" value={note} onChange={(e) => setNote(e.target.value)} className="w-64" maxLength={300} />
        </div>
        <Button type="submit" size="sm" disabled={busy || version === "" || problem !== null}>
          Publish version
        </Button>
        {problem && <p className="text-sm text-destructive">{problem}</p>}
      </form>

      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Version</TableHead>
              <TableHead>Note</TableHead>
              <TableHead>Published</TableHead>
              <TableHead>Stable</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {view !== null && versions.length === 0 && (
              <TableRow>
                <TableCell colSpan={4} className="py-6 text-center text-sm text-muted-foreground">
                  No versions published yet.
                </TableCell>
              </TableRow>
            )}
            {versions.map((v) => (
              <TableRow key={v.version}>
                <TableCell className="font-medium tabular-nums">{v.version}</TableCell>
                <TableCell className="text-sm">{v.note}</TableCell>
                <TableCell className="text-sm">{ago(v.published_at)}</TableCell>
                <TableCell>
                  {view?.stable === v.version ? (
                    <Badge>Stable</Badge>
                  ) : (
                    <Button size="sm" variant="outline" disabled={busy} onClick={() => void act(() => api.markSoftwareStable(v.version))} aria-label={`Mark ${v.version} stable`}>
                      Mark stable
                    </Button>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>

      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Gate</TableHead>
              <TableHead>Running</TableHead>
              <TableHead>Should run</TableHead>
              <TableHead>Update</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {view?.gates.map((gate) => (
              <GateChoice key={gate.device_id} gate={gate} versions={versions.map((v) => v.version)} stable={view.stable} busy={busy} onSave={(choice) => void act(() => api.setUpdateTarget(gate.device_id, targetBody(choice)))} />
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

function GateChoice({ gate, versions, stable, busy, onSave }: { gate: GateUpdate; versions: string[]; stable: string | null; busy: boolean; onSave: (choice: string) => void }) {
  const saved = choiceOf(gate);
  const [choice, setChoice] = useState(saved);
  useEffect(() => setChoice(saved), [saved]);
  return (
    <TableRow>
      <TableCell className="font-medium">{gate.device_id}</TableCell>
      <TableCell className="tabular-nums">{gate.running ?? ""}</TableCell>
      <TableCell>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={`Version for ${gate.device_id}`}
            value={choice}
            onChange={(e) => setChoice(e.target.value)}
            className="h-8 rounded-md border bg-background px-2 text-sm"
          >
            <option value={LEAVE}>Leave as it is</option>
            <option value={FOLLOW}>{stable ? `Follow stable (${stable})` : "Follow stable (none yet)"}</option>
            {versions.map((v) => (
              <option key={v} value={v}>
                {v}
              </option>
            ))}
          </select>
          <Button size="sm" variant="outline" disabled={busy || choice === saved} onClick={() => onSave(choice)} aria-label={`Save for ${gate.device_id}`}>
            Save
          </Button>
        </div>
      </TableCell>
      <TableCell className="text-sm">
        {stateLabel(gate.update_state)}
        {gate.update_note && <div className="text-xs text-muted-foreground">{gate.update_note}</div>}
      </TableCell>
    </TableRow>
  );
}
