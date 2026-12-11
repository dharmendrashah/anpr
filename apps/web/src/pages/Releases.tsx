import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";
import { PackageCheck, Rocket, Undo2 } from "lucide-react";
import type { ModelRecord, ReleaseAccuracy as Accuracy, ReleaseView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Term } from "../components/Term";
import { BUNDLE_TASKS, TASK_LABEL, candidatesOf, championOf, modelScore, suggestVersion, versionProblem } from "../lib/releases";

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

function ReleaseRow({ release, selected, onChanged, onError }: { release: ReleaseView; selected: boolean; onChanged: () => void; onError: (message: string | null) => void }) {
  const api = useApi();
  const [confirming, setConfirming] = useState<"release" | "withdraw" | null>(null);

  const act = async (kind: "release" | "withdraw") => {
    onError(null);
    try {
      if (kind === "release") await api.publishRelease(release.version);
      else await api.withdrawRelease(release.version);
      setConfirming(null);
      onChanged();
    } catch (e) {
      onError(message(e));
    }
  };

  return (
    <TableRow data-state={selected ? "selected" : undefined} aria-current={selected ? "true" : undefined}>
      <TableCell>
        <Link to={`/releases/${release.version}`} className="font-medium hover:underline">
          {release.version}
        </Link>
        <div className="max-w-56 text-xs text-muted-foreground">{release.notes || "No notes"}</div>
      </TableCell>
      <TableCell>
        {release.is_current && <Badge>Running on the gates</Badge>}
        {release.pinned_to.length > 0 && release.status === "released" && <Badge>Pilot on {release.pinned_to.join(", ")}</Badge>}
        {release.status === "draft" && <Badge variant="secondary">Draft</Badge>}
        {release.status === "released" && !release.is_current && release.pinned_to.length === 0 && <Badge variant="secondary">Replaced</Badge>}
        {release.status === "withdrawn" && <Badge variant="destructive">Withdrawn</Badge>}
      </TableCell>
      {BUNDLE_TASKS.map((task) => {
        const model = release.models[task];
        return (
          <TableCell key={task} className="font-mono text-xs">
            {model?.model_id ?? ""}
            {model && model.status !== "champion" && <div className="font-sans text-amber-700">{model.status === null ? "record removed" : `now ${model.status}`}</div>}
          </TableCell>
        );
      })}
      <TableCell className="hidden text-sm md:table-cell">{release.released_at ? new Date(release.released_at).toLocaleString() : ""}</TableCell>
      <TableCell className="text-right">
        {release.status === "draft" &&
          (confirming === "release" ? (
            <Button size="sm" onClick={() => void act("release")}>
              <Rocket />
              Yes, send to {release.pinned_to.length > 0 ? release.pinned_to.join(", ") : "every gate"}
            </Button>
          ) : (
            <span className="flex justify-end gap-2">
              <Button size="sm" onClick={() => setConfirming("release")}>
                <Rocket />
                Release
              </Button>
              <Button size="sm" variant="outline" onClick={() => void act("withdraw")}>
                Discard
              </Button>
            </span>
          ))}
        {release.status === "released" &&
          (confirming === "withdraw" ? (
            <Button size="sm" variant="destructive" onClick={() => void act("withdraw")}>
              Yes, withdraw{release.is_current || release.pinned_to.length > 0 ? " and go back to the previous release" : ""}
            </Button>
          ) : (
            <Button size="sm" variant="outline" onClick={() => setConfirming("withdraw")}>
              <Undo2 />
              Withdraw
            </Button>
          ))}
      </TableCell>
    </TableRow>
  );
}

function NewRelease({ releases, models, onCreated }: { releases: ReleaseView[]; models: ModelRecord[]; onCreated: () => void }) {
  const api = useApi();
  const suggested = suggestVersion(releases);
  const [version, setVersion] = useState<string | null>(null);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);
  const shown = version ?? suggested;
  const problem = versionProblem(shown, releases);
  const champions = BUNDLE_TASKS.map((task) => ({ task, model: championOf(models, task), waiting: candidatesOf(models, task).length }));
  const missing = champions.filter((c) => c.model === null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    const picked: Record<string, string> = {};
    for (const { task, model } of champions) if (model) picked[task] = model.id;
    try {
      await api.createRelease({ version: shown, notes: notes.trim(), models: picked });
      setVersion(null);
      setNotes("");
      onCreated();
    } catch (e) {
      setError(message(e));
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">New release</CardTitle>
        <CardDescription>Bundles the <Term term="champion">model in use</Term> for each job. Gates download a released bundle by themselves.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={(e) => void submit(e)} className="space-y-4">
          <ul className="space-y-1 text-sm">
            {champions.map(({ task, model, waiting }) => (
              <li key={task} className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-medium">{TASK_LABEL[task]}:</span>
                {model ? (
                  <>
                    <span className="font-mono text-xs">{model.id}</span>
                    <span className="text-muted-foreground">{modelScore(model)}</span>
                  </>
                ) : (
                  <span className="text-destructive">no model in use yet: promote one on the Training page</span>
                )}
                {waiting > 0 && <span className="text-xs text-muted-foreground">({waiting} <Term term="candidate">candidate{waiting === 1 ? "" : "s"}</Term> not promoted)</span>}
              </li>
            ))}
          </ul>
          <div className="grid gap-3 sm:grid-cols-[10rem_1fr]">
            <div className="space-y-2">
              <Label htmlFor="release-version">Version</Label>
              <Input id="release-version" value={shown} onChange={(e) => setVersion(e.target.value.trim())} aria-invalid={problem !== null} />
              {problem && <p className="text-xs text-destructive">{problem}</p>}
            </div>
            <div className="space-y-2">
              <Label htmlFor="release-notes">What changed</Label>
              <Input id="release-notes" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Fine-tuned digit reader, better on blurred plates" maxLength={1000} />
            </div>
          </div>
          {error && (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
          <Button type="submit" disabled={problem !== null || missing.length > 0}>
            <PackageCheck />
            Create draft
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

/** How the checked captures went for each software release, so a new release can be judged. */
function ReleaseAccuracy() {
  const api = useApi();
  const [rows, setRows] = useState<Accuracy[]>([]);
  useEffect(() => {
    api.edgeStats(720).then((s) => setRows(s.releases), () => undefined);
  }, [api]);
  const shown = rows.filter((r) => r.release_version !== "");
  if (shown.length === 0) return null;
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-medium">How each release did, last 30 days</h2>
      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Release</TableHead>
              <TableHead className="text-right">Vehicles</TableHead>
              <TableHead className="text-right">Checked</TableHead>
              <TableHead className="text-right">Read was right</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {shown.map((row) => (
              <TableRow key={row.release_version}>
                <TableCell className="font-mono">{row.release_version}</TableCell>
                <TableCell className="text-right tabular-nums">{row.events}</TableCell>
                <TableCell className="text-right tabular-nums">{row.checked}</TableCell>
                <TableCell className="text-right tabular-nums">{row.checked === 0 ? "none checked" : `${row.right} of ${row.checked} (${Math.round((100 * row.right) / row.checked)}%)`}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

export function Releases() {
  const api = useApi();
  const [releases, setReleases] = useState<ReleaseView[]>([]);
  const [models, setModels] = useState<ModelRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const { version } = useParams();

  const load = useCallback(async () => {
    try {
      const [r, m] = await Promise.all([api.releases(), api.models()]);
      setReleases(r.items);
      setModels(m.items);
      setError(null);
    } catch (e) {
      setError(message(e));
    }
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-6">
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <NewRelease releases={releases} models={models} onCreated={() => void load()} />
      <section className="space-y-3">
        <h2 className="text-sm font-medium">Releases</h2>
        {actionError && (
          <Alert variant="destructive">
            <AlertDescription>{actionError}</AlertDescription>
          </Alert>
        )}
        {releases.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing released yet.</p>
        ) : (
          <div className="overflow-x-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Version</TableHead>
                  <TableHead>Status</TableHead>
                  {BUNDLE_TASKS.map((task) => (
                    <TableHead key={task}>{TASK_LABEL[task]}</TableHead>
                  ))}
                  <TableHead className="hidden md:table-cell">Released</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {releases.map((release) => (
                  <ReleaseRow key={release.version} release={release} selected={release.version === version} onChanged={() => void load()} onError={setActionError} />
                ))}
              </TableBody>
            </Table>
          </div>
        )}
        {version && !releases.some((r) => r.version === version) && releases.length > 0 && <p className="text-sm text-muted-foreground">There is no release {version}.</p>}
      </section>
      <ReleaseAccuracy />
    </div>
  );
}
