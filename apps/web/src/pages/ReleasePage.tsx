import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { Rocket, Undo2 } from "lucide-react";
import type { ModelTypeSummary, ModelView, ReleaseView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ReleaseAccuracy } from "../components/ReleaseAccuracy";
import { modelLabel } from "../lib/modelTypes";
import { BUNDLE_TASKS, compareVersions, draftIsStale, releaseWord } from "../lib/releases";
import { modelScore } from "../lib/trainingWords";
import { rebuildDraft } from "./Releases";

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

/** The release the gates run before this one: the current one, or for the current one the one it followed. */
export function baselineFor(release: ReleaseView, all: ReleaseView[]): ReleaseView | null {
  const fleet = all.filter((r) => r.status === "released" && r.pinned_to.length === 0 && r.version !== release.version);
  const current = fleet.find((r) => r.is_current);
  if (current && release.status === "draft") return current;
  const older = fleet.filter((r) => compareVersions(r.version, release.version) < 0);
  return older.reduce<ReleaseView | null>((best, r) => (best === null || compareVersions(r.version, best.version) > 0 ? r : best), null);
}

function versionOf(models: ModelView[], id: string | undefined): ModelView | null {
  return models.find((m) => m.id === id) ?? null;
}

export function ReleasePage() {
  const { version = "" } = useParams();
  const api = useApi();
  const [releases, setReleases] = useState<ReleaseView[] | null>(null);
  const [models, setModels] = useState<ModelView[]>([]);
  const [types, setTypes] = useState<ModelTypeSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<"release" | "withdraw" | null>(null);

  const load = useCallback(async () => {
    try {
      const [r, m, t] = await Promise.all([api.releases(), api.models(), api.modelTypes()]);
      setReleases(r.items);
      setModels(m.items);
      setTypes(t.items);
    } catch (e) {
      setError(message(e));
    }
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  if (releases === null) return error ? <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert> : <p className="text-sm text-muted-foreground">Loading…</p>;
  const release = releases.find((r) => r.version === version);
  if (!release) {
    return (
      <div className="space-y-2">
        <h2 className="text-xl font-semibold tracking-tight">There is no release {version}.</h2>
        <p className="text-sm"><Link to="/releases" className="underline underline-offset-4">Back to Releases</Link></p>
      </div>
    );
  }

  const word = releaseWord(release, releases);
  const base = baselineFor(release, releases);
  const pilot = release.pinned_to.length > 0;
  const stale = types.length > 0 && (pilot ? false : draftIsStale(release, types));
  const hasReplaced = BUNDLE_TASKS.some((task) => release.models[task]?.status === "retired" || release.models[task]?.status === null);

  const act = async (run: () => Promise<unknown>) => {
    setError(null);
    try {
      await run();
      setConfirming(null);
      await load();
    } catch (e) {
      setError(message(e));
    }
  };

  const cannotRelease = release.status === "draft" && (stale || hasReplaced);

  return (
    <div className="space-y-6">
      <div>
        <p className="text-sm text-muted-foreground"><Link to="/releases" className="underline underline-offset-4">Releases</Link></p>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-xl font-semibold tracking-tight">Release {release.version}</h2>
          <Badge variant={word === "Withdrawn" ? "destructive" : word === "Draft" || word === "Replaced" ? "secondary" : "default"}>
            {word === "On one gate" ? `On one gate: ${release.pinned_to.join(", ")}` : word}
          </Badge>
        </div>
        <p className="text-sm text-muted-foreground">{release.notes || "No notes"}</p>
        {pilot && release.status === "draft" && <p className="text-sm text-muted-foreground">A pilot for {release.pinned_to.join(", ")} only.</p>}
      </div>

      {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}

      {cannotRelease && (
        <p className="text-sm text-amber-700" data-testid="stale">
          This draft is out of date: a model in it is no longer the chosen one. It cannot be released.
        </p>
      )}

      <div className="flex flex-wrap gap-2">
        {release.status === "draft" && confirming === "release" && (
          <Button onClick={() => void act(() => api.publishRelease(release.version))}>
            <Rocket />
            Yes, send to {pilot ? release.pinned_to.join(", ") : "every gate"}
          </Button>
        )}
        {release.status === "draft" && confirming !== "release" && (
          <Button disabled={cannotRelease} onClick={() => setConfirming("release")}>
            <Rocket />
            Release
          </Button>
        )}
        {release.status === "draft" && cannotRelease && !pilot && (
          <Button variant="outline" onClick={() => void act(() => rebuildDraft(api, release, types, releases))}>
            Rebuild draft
          </Button>
        )}
        {release.status === "draft" && (
          <Button variant="outline" onClick={() => void act(() => api.withdrawRelease(release.version))}>
            Discard
          </Button>
        )}
        {release.status === "released" && confirming === "withdraw" && (
          <Button variant="destructive" onClick={() => void act(() => api.withdrawRelease(release.version))}>
            Yes, withdraw{release.is_current || pilot ? " and go back to the previous release" : ""}
          </Button>
        )}
        {release.status === "released" && confirming !== "withdraw" && (
          <Button variant="outline" onClick={() => setConfirming("withdraw")}>
            <Undo2 />
            Withdraw
          </Button>
        )}
      </div>

      <section className="space-y-3">
        <h3 className="text-sm font-medium">{base ? `What changed since release ${base.version}` : "What is in it"}</h3>
        <div className="overflow-x-auto rounded-md border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Model</TableHead>
                <TableHead>{base ? `In ${base.version}` : "Before"}</TableHead>
                <TableHead>In {release.version}</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {BUNDLE_TASKS.map((task) => {
                const now = release.models[task];
                const before = base?.models[task];
                const nowModel = versionOf(models, now?.model_id);
                const beforeModel = versionOf(models, before?.model_id);
                const same = before !== undefined && before.model_id === now?.model_id;
                return (
                  <TableRow key={task}>
                    <TableCell>
                      <Link to={`/training/${task}`} className="font-medium hover:underline">{modelLabel(task)}</Link>
                    </TableCell>
                    <TableCell className="text-sm">{before ? (beforeModel ? `v${beforeModel.version}` : "a removed model") : "—"}</TableCell>
                    <TableCell className="text-sm">
                      {now ? (nowModel ? `v${nowModel.version}` : "a removed model") : "—"}
                      {nowModel && <p className="text-xs text-muted-foreground">{modelScore(nowModel)}</p>}
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">
                      {base ? (same ? "Same" : "Changed") : ""}
                      {now && now.status !== "champion" && <p className="text-amber-700">{now.status === null ? "record removed" : now.status === "retired" ? "replaced since" : "not chosen"}</p>}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      </section>

      {release.status === "released" || release.status === "withdrawn" ? <ReleaseAccuracy only={release.version} /> : null}
    </div>
  );
}
