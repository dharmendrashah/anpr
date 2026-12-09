import { useCallback, useEffect, useState, type FormEvent } from "react";
import { PackageCheck, Rocket, Undo2 } from "lucide-react";
import type { ModelRecord, ReleaseView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { BUNDLE_TASKS, TASK_LABEL, candidatesOf, championOf, modelScore, suggestVersion, versionProblem } from "../lib/releases";

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

function ReleaseCard({ release, onChanged }: { release: ReleaseView; onChanged: () => void }) {
  const api = useApi();
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<"release" | "withdraw" | null>(null);

  const act = async (kind: "release" | "withdraw") => {
    setError(null);
    try {
      if (kind === "release") await api.publishRelease(release.version);
      else await api.withdrawRelease(release.version);
      setConfirming(null);
      onChanged();
    } catch (e) {
      setError(message(e));
    }
  };

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center gap-2">
          <CardTitle className="text-base">Release {release.version}</CardTitle>
          {release.is_current && <Badge>Running on the gates</Badge>}
          {release.status === "draft" && <Badge variant="secondary">Draft</Badge>}
          {release.status === "released" && !release.is_current && <Badge variant="secondary">Released, replaced</Badge>}
          {release.status === "withdrawn" && <Badge variant="destructive">Withdrawn</Badge>}
        </div>
        <CardDescription>
          {release.notes || "No notes"}
          {release.released_at && ` · released ${new Date(release.released_at).toLocaleString()}`}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          {BUNDLE_TASKS.map((task) => {
            const model = release.models[task];
            return (
              <div key={task} className="contents">
                <dt className="text-muted-foreground">{TASK_LABEL[task]}</dt>
                <dd className="break-all font-mono text-xs">
                  {model?.model_id ?? "–"}
                  {model && model.status !== "champion" && (
                    <span className="ml-2 font-sans text-amber-700">{model.status === null ? "record removed" : `now ${model.status}`}</span>
                  )}
                </dd>
              </div>
            );
          })}
        </dl>
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        {release.status === "draft" && (
          <div className="flex flex-wrap gap-2">
            {confirming === "release" ? (
              <Button size="sm" onClick={() => void act("release")}>
                <Rocket />
                Yes, send to every gate
              </Button>
            ) : (
              <Button size="sm" onClick={() => setConfirming("release")}>
                <Rocket />
                Release
              </Button>
            )}
            <Button size="sm" variant="outline" onClick={() => void act("withdraw")}>
              Discard
            </Button>
          </div>
        )}
        {release.status === "released" && (
          <div className="flex flex-wrap gap-2">
            {confirming === "withdraw" ? (
              <Button size="sm" variant="destructive" onClick={() => void act("withdraw")}>
                Yes, withdraw {release.is_current ? "and go back to the previous release" : ""}
              </Button>
            ) : (
              <Button size="sm" variant="outline" onClick={() => setConfirming("withdraw")}>
                <Undo2 />
                Withdraw
              </Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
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
        <CardDescription>Bundles the current champion of each model. Gates download a released bundle by themselves.</CardDescription>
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
                  <span className="text-destructive">no champion yet: promote a model on the Training page</span>
                )}
                {waiting > 0 && <span className="text-xs text-muted-foreground">({waiting} candidate{waiting === 1 ? "" : "s"} not promoted)</span>}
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

export function Releases() {
  const api = useApi();
  const [releases, setReleases] = useState<ReleaseView[]>([]);
  const [models, setModels] = useState<ModelRecord[]>([]);
  const [error, setError] = useState<string | null>(null);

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
        {releases.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nothing released yet.</p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {releases.map((release) => (
              <ReleaseCard key={release.version} release={release} onChanged={() => void load()} />
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
