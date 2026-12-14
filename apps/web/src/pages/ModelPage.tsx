import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";
import type { JobRecord, ModelTypeSummary, ModelView, Verdict } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Clock, Play } from "lucide-react";
import { MeasureChart } from "../components/MeasureChart";
import { RunningJob } from "../components/RunningJob";
import { Term } from "../components/Term";
import { estimateTrainingSeconds, formatDuration } from "../lib/eta";
import { isTrial, TRIAL_NOTE } from "../lib/modelTypes";
import { jobOutcome, modelScore, modelStatusName } from "../lib/trainingWords";
import { useQueryState } from "../lib/urlState";
import { buildJob, statusVariant } from "./Training";

const PAGE_DEFAULTS = { model: "" };
const DEFAULT_EPOCHS = { train: 50, train_ocr: 120, train_digits: 30 };

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

const goldenOf = (model: ModelView): string | null => model.metrics?.golden_version ?? model.ocr?.golden_version ?? null;

const shown = (value: number | null, unit: "score" | "percent"): string =>
  value === null ? "—" : unit === "percent" ? `${(value * 100).toFixed(1)}%` : value.toFixed(3);

/** The training run that made a model, found by the model id in its result. */
const runOf = (jobs: JobRecord[], model: ModelView): JobRecord | undefined =>
  jobs.find((job) => job.result["model_id"] === model.id);

export function ModelPage() {
  const { task = "" } = useParams();
  const api = useApi();
  const [type, setType] = useState<ModelTypeSummary | null | undefined>(undefined);
  const [versions, setVersions] = useState<ModelView[]>([]);
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [waiting, setWaiting] = useState<number | null>(null);
  const [autoMin, setAutoMin] = useState<number | null>(null);
  const [epochs, setEpochs] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [query] = useQueryState(PAGE_DEFAULTS);
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 5000);
    return () => clearInterval(timer);
  }, []);

  const chosen = type?.chosen ?? null;
  // the version being looked at: the one in the address, else the newest run, else the chosen one
  const selected = versions.find((v) => v.id === query.model) ?? type?.newest_candidate ?? chosen;
  const compareWith = selected !== null && selected !== undefined && selected.id !== chosen?.id ? selected.id : null;

  const load = useCallback(async () => {
    try {
      const [t, m, j] = await Promise.all([api.modelTypes(), api.models(task), api.jobs()]);
      setType(t.items.find((item) => item.task === task) ?? null);
      setVersions([...m.items].sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id)));
      setJobs(j.items);
      api.trainingTally().then(
        (tally) => {
          setWaiting(tally.waiting);
          setAutoMin(tally.auto_train_min ?? null);
        },
        () => setWaiting(null),
      );
    } catch (e) {
      setError(message(e));
    }
  }, [api, task]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 10000);
    return () => clearInterval(timer);
  }, [load]);

  const chosenId = chosen?.id;
  useEffect(() => {
    setVerdict(null);
    if (compareWith === null) return;
    let current = true;
    api.compareModels(compareWith, chosenId).then(
      (v) => current && setVerdict(v),
      (e: unknown) => current && setError(message(e)),
    );
    return () => {
      current = false;
    };
  }, [api, compareWith, chosenId]);

  if (type === undefined) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (type === null) {
    return (
      <div className="space-y-2">
        <h2 className="text-xl font-semibold tracking-tight">No such model</h2>
        <p className="text-sm text-muted-foreground">
          <Link to="/training" className="underline underline-offset-4">Back to the four models</Link>
        </p>
      </div>
    );
  }

  const act = async (run: () => Promise<{ promoted: boolean; reasons: string[] }>, done: string) => {
    setError(null);
    setNotice(null);
    try {
      const result = await run();
      setNotice(result.promoted ? done : `Not chosen: ${result.reasons.join("; ")}`);
    } catch (e) {
      setError(message(e));
    }
    await load();
  };

  const trainJob = type.train_job === "train_ocr" || type.train_job === "train_digits" ? type.train_job : "train";
  const epochCount = epochs ?? DEFAULT_EPOCHS[trainJob];
  const start = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const created = await api.createJob(buildJob(trainJob, { task, epochs: epochCount, confidence: 0.7, prefix: "" }));
      setNotice(`Job ${created.job.id} started on ${created.worker}.`);
    } catch (e) {
      setError(message(e));
    }
    await load();
  };

  const measure = async (ids: string[]) => {
    setError(null);
    setNotice(null);
    try {
      const created = await api.createJob({ kind: "rescore", params: { task, model_ids: ids } });
      setNotice(`Measuring ${ids.length === 1 ? "1 version" : `${ids.length} versions`} again on the golden set (job ${created.job.id}). It takes a few minutes.`);
    } catch (e) {
      setError(message(e));
    }
    await load();
  };

  const choose = (model: ModelView) => {
    const other = chosen !== null && goldenOf(model) !== goldenOf(chosen);
    const text = `Make v${model.version} the chosen model without the checks? Nothing will stop it if it is worse.${other ? " Its score is on a different golden set from the chosen model's, so the two cannot be compared yet: measure both again first." : ""}`;
    if (window.confirm(text)) void act(() => api.choose(model.id), `v${model.version} is now the chosen model. Put the chosen one back from the table if this was a mistake.`);
  };

  const measuring = jobs.filter((job) => job.kind === "rescore" && job.params["task"] === task);
  const measuringNow = measuring.filter((job) => job.status === "running" || job.status === "queued");
  const lastMeasure = [...measuring].sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const canMeasure = task !== "plate_ocr";
  const runs = jobs.filter((job) => (job.kind === "train" && job.params["task"] === task) || (job.kind === "train_ocr" && task === "plate_ocr") || (job.kind === "train_digits" && task === "plate_digits"));
  const live = runs.filter((job) => job.status === "running" || job.status === "queued");
  const noModel = runs.filter((job) => !live.includes(job) && job.result["model_id"] === undefined);
  const heldBy = (model: ModelView) => (model.released_in.length > 0 ? `release ${model.released_in.join(", ")}` : "—");

  return (
    <div className="space-y-6">
      <div>
        <p className="text-sm text-muted-foreground">
          <Link to="/training" className="underline underline-offset-4">Models</Link>
        </p>
        <h2 className="text-xl font-semibold tracking-tight">{type.label}</h2>
        <p className="text-sm text-muted-foreground">{type.does}</p>
        {isTrial(task) && <p className="text-sm text-muted-foreground">{TRIAL_NOTE}</p>}
      </div>

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {notice && (
        <div role="status" className="rounded-md border bg-muted/50 p-3 text-sm">
          {notice}
        </div>
      )}

      {live.map((job) => (
        <RunningJob key={job.id} job={job} now={now} />
      ))}

      {measuringNow.map((job) => (
        <div key={job.id} role="status" data-testid="measuring" className="rounded-md border border-primary/30 p-3 text-sm">
          Measuring the versions again on the golden set (job {job.id}). {job.status === "queued" ? "Waiting for a worker machine to start." : "It takes a few minutes."}
        </div>
      ))}
      {measuringNow.length === 0 && lastMeasure?.status === "failed" && (
        <Alert variant="destructive">
          <AlertDescription>Measuring again failed: {lastMeasure.message || "no reason given"}</AlertDescription>
        </Alert>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="text-base">
            {selected ? `v${selected.version}${selected.id === chosen?.id ? ", the chosen model" : ""}` : "No model yet"}
          </CardTitle>
          {selected && <CardDescription>{modelScore(selected)}</CardDescription>}
        </CardHeader>
        <CardContent className="space-y-4">
          {selected && selected.id === chosen?.id && (
            <p className="text-sm" data-testid="verdict">This is the chosen model.{type.in_bundle && heldBy(selected) === "—" ? " It is not in a release yet." : ""}</p>
          )}
          {selected && selected.id !== chosen?.id && (
            <>
              <p className="text-sm font-medium" data-testid="verdict">
                {selected.status === "retired" && "Replaced. "}
                {verdict ? verdict.headline : "Comparing…"}
              </p>
              {selected.status === "candidate" && (
                <Button type="button" size="sm" disabled={!verdict?.passes} onClick={() => void act(() => api.promote(selected.id), `v${selected.version} is now the chosen model.`)}>
                  Promote
                </Button>
              )}
              {selected.status === "retired" && (
                <Button type="button" size="sm" variant="outline" onClick={() => void act(() => api.putBack(selected.id), `v${selected.version} is the chosen model again.`)}>
                  Put back in use
                </Button>
              )}
              {verdict && verdict.measures.length > 0 && (
                <div className="space-y-3">
                  <MeasureChart measures={verdict.measures} />
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Measure</TableHead>
                        <TableHead>{chosen ? `Chosen (v${chosen.version})` : "Chosen"}</TableHead>
                        <TableHead>{`This one (v${selected.version})`}</TableHead>
                        <TableHead />
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {verdict.measures.map((m) => (
                        <TableRow key={m.label}>
                          <TableCell>{m.label}</TableCell>
                          <TableCell>{shown(m.base, m.unit)}</TableCell>
                          <TableCell>{shown(m.other, m.unit)}</TableCell>
                          <TableCell className="text-xs text-muted-foreground">{m.worse ? "worse" : m.base === null ? "not comparable" : ""}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                  {verdict.images !== null && <p className="text-xs text-muted-foreground">Scored on {verdict.images} pictures of the <Term term="golden">golden set</Term>.</p>}
                </div>
              )}
            </>
          )}
          {task === "truck_front" && selected && (
            <p className="text-sm text-muted-foreground" data-testid="front-exam">
              Front exam: {selected.front_exam ? (selected.front_exam.passed ? "passed" : "not passed") : "not run"}. A front finder that passes may be tried on one pilot gate: see <Link to="/releases" className="underline underline-offset-4">Releases</Link>.
            </p>
          )}
          {task === "plate_ocr" && (
            <p className="text-sm text-muted-foreground" data-testid="golden-freeze">
              Once a model of this type is chosen, no new pictures can be added to the golden set.
            </p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Versions</CardTitle>
          <CardDescription>The newest first. Scores are on the golden set named in the table; compare only scores from the same one. Measuring again puts a version on today&apos;s golden set.</CardDescription>
          {canMeasure && versions.length > 0 && (
            <div>
              <Button type="button" size="sm" variant="outline" disabled={measuringNow.length > 0} onClick={() => void measure([])}>
                Measure all versions again
              </Button>
            </div>
          )}
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Version</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Score</TableHead>
                <TableHead className="hidden sm:table-cell">Golden set</TableHead>
                <TableHead className="hidden sm:table-cell">Made by</TableHead>
                <TableHead>On the gates</TableHead>
                <TableHead>Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {versions.length === 0 && noModel.length === 0 && (
                <TableRow>
                  <TableCell colSpan={7} className="py-8 text-center text-muted-foreground">No versions yet.</TableCell>
                </TableRow>
              )}
              {noModel.map((job) => (
                <TableRow key={job.id}>
                  <TableCell>Run {job.id}</TableCell>
                  <TableCell><Badge variant={statusVariant(job.status)}>{job.status}</Badge></TableCell>
                  <TableCell colSpan={4} className="whitespace-normal text-xs text-muted-foreground">{jobOutcome(job) || "No model came out of this run."}</TableCell>
                </TableRow>
              ))}
              {versions.map((model) => {
                const run = runOf(jobs, model);
                return (
                  <TableRow key={model.id} data-selected={model.id === selected?.id}>
                    <TableCell>
                      <Link to={`/training/${task}?model=${model.id}`} className="font-medium underline-offset-4 hover:underline">v{model.version}</Link>
                      <p className="font-mono text-xs text-muted-foreground">{model.id}</p>
                    </TableCell>
                    <TableCell><Badge variant={statusVariant(model.status)}>{modelStatusName(model.status)}</Badge></TableCell>
                    <TableCell className="text-sm">{modelScore(model)}</TableCell>
                    <TableCell className="hidden font-mono text-xs sm:table-cell">{(model.metrics?.golden_version ?? model.ocr?.golden_version ?? "—").slice(0, 8)}</TableCell>
                    <TableCell className="hidden text-xs text-muted-foreground sm:table-cell">{run ? `run ${run.id}` : "added by hand"}</TableCell>
                    <TableCell className="text-sm">{heldBy(model)}</TableCell>
                    <TableCell className="space-x-2 whitespace-nowrap">
                      {canMeasure && (
                        <Button type="button" size="sm" variant="outline" aria-label={`Measure v${model.version} again`} disabled={measuringNow.length > 0} onClick={() => void measure([model.id])}>
                          Measure again
                        </Button>
                      )}
                      {model.status !== "champion" && (
                        <Button type="button" size="sm" variant="outline" aria-label={`Choose v${model.version}`} onClick={() => choose(model)}>
                          Choose
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      {type.trained_here ? (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Train a new version</CardTitle>
            <CardDescription>The new version is a candidate until it is promoted. Workers are spot VMs that delete themselves.</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={start} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 lg:items-end">
              <div className="space-y-2">
                <Label htmlFor="epochs"><Term term="epoch">Epochs</Term></Label>
                <Input id="epochs" type="number" min={1} value={epochCount} onChange={(e) => setEpochs(Number(e.target.value))} />
              </div>
              <Button type="submit">
                <Play /> Start
              </Button>
              {waiting !== null && waiting > 0 && (
                <p className="text-sm text-muted-foreground sm:col-span-2 lg:col-span-4" data-testid="pool-warning">
                  Up to {waiting} checked picture{waiting === 1 ? " is" : "s are"} waiting. Starting a run takes them out of the pool for new golden and exam top-ups.
                </p>
              )}
              <p className="text-sm text-muted-foreground sm:col-span-2 lg:col-span-4" data-testid="auto-train">
                {!type.auto_train || autoMin === null
                  ? "Training does not start by itself for this model."
                  : `Training starts by itself when ${autoMin} checked pictures are waiting, at most once a day. ${
                      type.auto_promote
                        ? "A run that beats the chosen model by a clear margin on a large golden set becomes the chosen model by itself."
                        : "The new model is never promoted by it."
                    }`}
              </p>
              <p className="flex items-center gap-2 text-sm text-muted-foreground sm:col-span-2 lg:col-span-4">
                <Clock className="size-4" />
                Estimated time: about {formatDuration(estimateTrainingSeconds(jobs, task, epochCount, trainJob))} (starting the GPU machine, training, then measuring on the golden set).
              </p>
            </form>
          </CardContent>
        </Card>
      ) : (
        <p className="text-sm text-muted-foreground" data-testid="not-trained-here">Trained outside the hub for now. Its versions are added by hand.</p>
      )}
    </div>
  );
}
