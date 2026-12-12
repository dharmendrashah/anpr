import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { PackageCheck, Rocket, Undo2 } from "lucide-react";
import type { DeviceView, ModelTypeSummary, ModelView, ReleaseView } from "../api/types.gen";
import type { Api } from "../api/client";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { GatesCell } from "../components/GatesCell";
import { ReleaseAccuracy } from "../components/ReleaseAccuracy";
import { Term } from "../components/Term";
import { modelLabel } from "../lib/modelTypes";
import { BUNDLE_TASKS, allGatesProblem, candidatesOf, championOf, nextStep, pilotFrontFinders, proposeRelease, releaseWord, suggestVersion, versionProblem } from "../lib/releases";
import { modelScore, modelStatusName } from "../lib/trainingWords";

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

function versionName(models: ModelView[], id: string): string {
  const found = models.find((m) => m.id === id);
  return found ? `v${found.version}` : "a removed model";
}

function ReleaseRow({ release, all, gates, models, onChanged, onError }: { release: ReleaseView; all: ReleaseView[]; gates: DeviceView[]; models: ModelView[]; onChanged: () => void; onError: (message: string | null) => void }) {
  const api = useApi();
  const word = releaseWord(release, all);
  const running = gates.filter((g) => g.release_version === release.version).map((g) => g.id);
  const widenProblem = word === "On one gate" ? allGatesProblem(release) : null;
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

  const toAllGates = async () => {
    onError(null);
    const models: Record<string, string> = {};
    for (const task of BUNDLE_TASKS) {
      const file = release.models[task];
      if (file) models[task] = file.model_id;
    }
    try {
      await api.createRelease({ version: suggestVersion(all), notes: `To all gates, from pilot ${release.version}`, models });
      onChanged();
    } catch (e) {
      onError(message(e));
    }
  };

  return (
    <TableRow>
      <TableCell>
        <Link to={`/releases/${release.version}`} className="font-medium hover:underline">
          {release.version}
        </Link>
        <div className="max-w-56 text-xs text-muted-foreground">{release.notes || "No notes"}</div>
      </TableCell>
      <TableCell>
        <Badge variant={word === "Withdrawn" ? "destructive" : word === "Draft" || word === "Replaced" ? "secondary" : "default"}>
          {word === "On one gate" ? `On one gate: ${release.pinned_to.join(", ")}` : word}
        </Badge>
        {word === "Draft" && release.pinned_to.length > 0 && <div className="text-xs text-muted-foreground">Pilot for {release.pinned_to.join(", ")}</div>}
        {running.length > 0 && <div className="text-xs text-muted-foreground">Running on {running.join(", ")}</div>}
      </TableCell>
      {BUNDLE_TASKS.map((task) => {
        const model = release.models[task];
        return (
          <TableCell key={task} className="text-sm">
            {model ? versionName(models, model.model_id) : ""}
            {model && model.status !== "champion" && <div className="font-sans text-amber-700">{model.status === null ? "record removed" : `now ${modelStatusName(model.status).toLowerCase()}`}</div>}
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
        {word === "On one gate" && (
          <div className="mb-2 flex flex-col items-end gap-1">
            <Button size="sm" variant="outline" disabled={widenProblem !== null} onClick={() => void toAllGates()}>
              To all gates
            </Button>
            {widenProblem ? <span className="max-w-60 text-left text-xs text-muted-foreground">{widenProblem}</span> : <span className="max-w-60 text-left text-xs text-muted-foreground">Makes a draft for every gate. This gate keeps the pilot until you withdraw it.</span>}
          </div>
        )}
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

/** A draft is never edited. Rebuilding sets it aside and makes a new one from the chosen models. */
export async function rebuildDraft(api: Api, draft: ReleaseView, types: ModelTypeSummary[], releases: ReleaseView[]): Promise<void> {
  const models: Record<string, string> = {};
  for (const type of types) if (type.in_bundle && type.chosen !== null) models[type.task] = type.chosen.id;
  await api.withdrawRelease(draft.version);
  await api.createRelease({ version: suggestVersion(releases), notes: draft.notes, models });
}

function ProposalBanner({ types, releases, onChanged }: { types: ModelTypeSummary[]; releases: ReleaseView[]; onChanged: () => void }) {
  const api = useApi();
  const [error, setError] = useState<string | null>(null);
  if (types.length === 0) return null;
  const proposal = proposeRelease(types, releases);

  const run = async (action: () => Promise<unknown>) => {
    setError(null);
    try {
      await action();
      onChanged();
    } catch (e) {
      setError(message(e));
    }
  };

  const body = () => {
    if (proposal.kind === "nothing") return <p className="text-sm text-muted-foreground">{proposal.text}</p>;
    if (proposal.kind === "create") {
      return (
        <>
          <p className="text-sm">Release {proposal.version} would put these on every gate: {proposal.changes.join("; ")}.</p>
          <Button size="sm" onClick={() => void run(() => api.createRelease({ version: proposal.version, notes: proposal.notes, models: proposal.models }))}>
            <PackageCheck />
            Create draft {proposal.version}
          </Button>
        </>
      );
    }
    const draft = proposal.release;
    if (!proposal.stale) {
      return (
        <p className="text-sm">
          Draft {draft.version} holds the chosen models. <Link to={`/releases/${draft.version}`} className="underline underline-offset-4">Open it</Link> to release it.
        </p>
      );
    }
    return (
      <>
        <p className="text-sm text-amber-700">Draft {draft.version} is out of date: the chosen models changed after it was made. It cannot be released.</p>
        <Button size="sm" variant="outline" onClick={() => void run(() => rebuildDraft(api, draft, types, releases))}>
          Rebuild draft
        </Button>
      </>
    );
  };

  return (
    <section className="space-y-2 rounded-md border p-4" data-testid="proposal">
      <h2 className="text-sm font-medium">Proposed release</h2>
      {body()}
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
    </section>
  );
}

function ModelsOnGates({ types }: { types: ModelTypeSummary[] }) {
  if (types.length === 0) return null;
  return (
    <section className="space-y-3">
      <h2 className="text-sm font-medium">Chosen models and what the gates run</h2>
      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Model</TableHead>
              <TableHead>Chosen</TableHead>
              <TableHead>On the gates</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {types.map((type) => (
              <TableRow key={type.task}>
                <TableCell>
                  <Link to={`/training/${type.task}`} className="font-medium hover:underline">{type.label}</Link>
                </TableCell>
                <TableCell className="text-sm">{type.chosen ? `v${type.chosen.version}` : <span className="text-muted-foreground">None yet</span>}</TableCell>
                <TableCell className="text-sm">
                  <GatesCell type={type} />
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

function NewRelease({ releases, models, gates, onCreated }: { releases: ReleaseView[]; models: ModelView[]; gates: DeviceView[]; onCreated: () => void }) {
  const api = useApi();
  const suggested = suggestVersion(releases);
  const [version, setVersion] = useState<string | null>(null);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pilot, setPilot] = useState(false);
  const [gate, setGate] = useState("");
  const [front, setFront] = useState<string | null>(null);
  const shown = version ?? suggested;
  const problem = versionProblem(shown, releases);
  const frontChoices = pilotFrontFinders(models);
  const frontChoice = pilot ? frontChoices.find((m) => m.id === front) ?? championOf(models, "truck_front") ?? frontChoices[0] ?? null : null;
  const champions = BUNDLE_TASKS.map((task) => ({
    task,
    model: task === "truck_front" && pilot ? frontChoice : championOf(models, task),
    waiting: candidatesOf(models, task).length,
  }));
  const missing = champions.filter((c) => c.model === null);
  const needsGate = pilot && gate === "";

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    const picked: Record<string, string> = {};
    for (const { task, model } of champions) if (model) picked[task] = model.id;
    try {
      await api.createRelease({ version: shown, notes: notes.trim(), models: picked, ...(pilot ? { pinned_to: [gate] } : {}) });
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
        <CardDescription>For a pilot on one gate, or a release made by hand. Bundles the chosen model for each job. Gates download a released bundle by themselves.</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={(e) => void submit(e)} className="space-y-4">
          <ul className="space-y-1 text-sm">
            {champions.map(({ task, model, waiting }) => (
              <li key={task} className="flex flex-wrap items-baseline gap-x-2">
                <span className="font-medium">{modelLabel(task)}:</span>
                {model ? (
                  <>
                    <span>v{model.version}</span>
                    <span className="text-muted-foreground">{modelScore(model)}</span>
                  </>
                ) : (
                  <span className="text-destructive">no chosen model yet: choose one on the Models page</span>
                )}
                {waiting > 0 && <span className="text-xs text-muted-foreground">({waiting} <Term term="candidate">candidate{waiting === 1 ? "" : "s"}</Term> not chosen)</span>}
              </li>
            ))}
          </ul>
          <div className="space-y-2">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={pilot} onChange={(e) => setPilot(e.target.checked)} />
              Pilot on one gate
            </label>
            {pilot && (
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-2">
                  <Label htmlFor="pilot-gate">Gate</Label>
                  <select id="pilot-gate" className="h-9 w-full rounded-md border bg-transparent px-2 text-sm" value={gate} onChange={(e) => setGate(e.target.value)}>
                    <option value="">Pick a gate</option>
                    {gates.map((g) => (
                      <option key={g.id} value={g.id}>{g.id}</option>
                    ))}
                  </select>
                </div>
                <div className="space-y-2">
                  <Label htmlFor="pilot-front">Vehicle front finder</Label>
                  <select id="pilot-front" className="h-9 w-full rounded-md border bg-transparent px-2 text-sm" value={frontChoice?.id ?? ""} onChange={(e) => setFront(e.target.value)}>
                    {frontChoices.map((m) => (
                      <option key={m.id} value={m.id}>v{m.version} ({m.status === "champion" ? "chosen" : "passed the exam"})</option>
                    ))}
                  </select>
                </div>
                <p className="text-xs text-muted-foreground sm:col-span-2">A pilot goes to this gate only. The other gates keep the release they have. The pin cannot be changed later.</p>
              </div>
            )}
          </div>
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
          <Button type="submit" disabled={problem !== null || missing.length > 0 || needsGate}>
            <PackageCheck />
            Create draft
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

export function Releases() {
  const api = useApi();
  const [releases, setReleases] = useState<ReleaseView[]>([]);
  const [models, setModels] = useState<ModelView[]>([]);
  const [types, setTypes] = useState<ModelTypeSummary[]>([]);
  const [gates, setGates] = useState<DeviceView[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [r, m, t] = await Promise.all([api.releases(), api.models(), api.modelTypes()]);
      setReleases(r.items);
      setModels(m.items);
      setTypes(t.items);
      api.edgeDevices().then((d) => setGates(d.items), () => undefined);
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
      <p className="text-sm text-muted-foreground" data-testid="next-step">Next: {nextStep(releases, models)}</p>
      <ProposalBanner types={types} releases={releases} onChanged={() => void load()} />
      <ModelsOnGates types={types} />
      <NewRelease releases={releases} models={models} gates={gates} onCreated={() => void load()} />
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
                    <TableHead key={task}>{modelLabel(task)}</TableHead>
                  ))}
                  <TableHead className="hidden md:table-cell">Released</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {releases.map((release) => (
                  <ReleaseRow key={release.version} release={release} all={releases} gates={gates} models={models} onChanged={() => void load()} onError={setActionError} />
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </section>
      <ReleaseAccuracy />
    </div>
  );
}
