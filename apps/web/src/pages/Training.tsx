import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { JobBody, JobRecord, ModelView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Clock, Play } from "lucide-react";
import { Progress } from "@/components/ui/progress";
import { estimate, estimateTrainingSeconds, formatDuration } from "../lib/eta";
import { modelLabel } from "../lib/modelTypes";
import { oneOf, useQueryState } from "../lib/urlState";
import { Term } from "../components/Term";
import { jobOutcome, kindName, modelScore, modelStatusName } from "../lib/trainingWords";

const TASKS = ["plate", "truck_front"] as const;
const KINDS = ["train", "train_ocr", "tidy", "prelabel", "ingest"] as const;
// the job form lives in the address, so a link opens the form already set up
const TRAINING_DEFAULTS = { kind: "train", task: "plate" };
type Kind = JobBody["kind"];

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

export function buildJob(kind: Kind, form: { task: string; epochs: number; confidence: number; prefix: string }): JobBody {
  if (kind === "ingest") return { kind, params: { prefix: form.prefix } };
  if (kind === "tidy") return { kind, params: {} };
  if (kind === "train_ocr") return { kind, params: { epochs: form.epochs } };
  if (kind === "prelabel") {
    return { kind, params: { device: "0", auto_accept_min_confidence: form.confidence } };
  }
  return { kind, params: { task: form.task, epochs: form.epochs } };
}

export function Training() {
  const api = useApi();
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [models, setModels] = useState<ModelView[]>([]);
  const [waiting, setWaiting] = useState<number | null>(null);
  const [autoMin, setAutoMin] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [query, setQuery] = useQueryState(TRAINING_DEFAULTS);
  const kind = oneOf(query.kind, KINDS, "train") as Kind;
  const task = oneOf(query.task, TASKS, "plate");
  const setKind = (next: Kind) => setQuery({ kind: next });
  const [rest, setForm] = useState({ epochs: 50, confidence: 0.7, prefix: "gs://anpr-hub-lh-jss/images/" });
  const form = { ...rest, task };

  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 5000);
    return () => clearInterval(timer);
  }, []);

  const load = useCallback(async () => {
    try {
      const [j, m] = await Promise.all([api.jobs(), api.models()]);
      setJobs(j.items);
      setModels(m.items);
      api.trainingTally().then(
        (t) => {
          setWaiting(t.waiting);
          setAutoMin(t.auto_train_min ?? null);
        },
        () => setWaiting(null),
      );
    } catch (e) {
      setError(message(e));
    }
  }, [api]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 10000);
    return () => clearInterval(timer);
  }, [load]);

  const start = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    try {
      const created = await api.createJob(buildJob(kind, form));
      setNotice(`Job ${created.job.id} started on ${created.worker}.`);
    } catch (e) {
      setError(message(e));
    }
    await load();
  };

  const promote = async (id: string) => {
    setError(null);
    setNotice(null);
    try {
      const result = await api.promote(id);
      setNotice(result.promoted ? `${id} is now the champion.` : `Not promoted: ${result.reasons.join("; ")}`);
    } catch (e) {
      setError(message(e));
    }
    await load();
  };

  const field = "h-10 w-full rounded-md border border-input bg-background px-3 text-sm shadow-xs outline-none focus-visible:ring-2 focus-visible:ring-ring";
  const statusVariant = (status: string) =>
    status === "succeeded" || status === "champion" ? "default" : status === "failed" ? "destructive" : "secondary";

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">Training</h2>
        <p className="text-sm text-muted-foreground">Train a better model on a cloud GPU. A model goes into use only when it scores better on the <Term term="golden">golden set</Term>.</p>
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

      {jobs.filter((j) => j.status === "running" || j.status === "queued").map((job) => (
        <RunningJob key={job.id} job={job} now={now} />
      ))}

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Start a job</CardTitle>
          <CardDescription>Training jobs for different models can run together; other jobs run alone. Workers are spot VMs that delete themselves.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={start} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 lg:items-end">
            <div className="space-y-2">
              <Label htmlFor="kind">Kind</Label>
              <select id="kind" className={field} value={kind} onChange={(e) => {
                  const next = e.target.value as Kind;
                  setKind(next);
                  setForm({ ...rest, epochs: next === "train_ocr" ? 120 : 50 }); // each kind has its own usual length
                }}>
                <option value="train">Train a finder (truck front or plate)</option>
                <optgroup label="Advanced">
                  <option value="train_ocr">Train the plate reader (OCR)</option>
                  <option value="tidy">Tidy labels (reject images without a vehicle front)</option>
                  <option value="prelabel">Pre-mark pictures with the AI</option>
                  <option value="ingest">Get new pictures</option>
                </optgroup>
              </select>
            </div>
            {kind === "train_ocr" && (
              <>
                <div className="space-y-2">
                  <Label htmlFor="ocr-epochs"><Term term="epoch">Epochs</Term></Label>
                  <Input id="ocr-epochs" type="number" min={1} value={form.epochs} onChange={(e) => setForm({ ...rest, epochs: Number(e.target.value) })} />
                </div>
                <p className="text-sm text-muted-foreground sm:col-span-2">
                  Teaches the reader to read the plate number from the plates you typed. Plates of the golden set
                  are kept for the test and never used to train. The more plates are typed, the better it reads.
                </p>
              </>
            )}
            {kind === "train" && (
              <>
                <div className="space-y-2">
                  <Label htmlFor="task">Model</Label>
                  <select id="task" className={field} value={form.task} onChange={(e) => setQuery({ task: e.target.value })}>
                    {TASKS.map((t) => (
                      <option key={t} value={t}>
                        {modelLabel(t)}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-2">
                  <Label htmlFor="epochs"><Term term="epoch">Epochs</Term></Label>
                  <Input id="epochs" type="number" min={1} value={form.epochs} onChange={(e) => setForm({ ...rest, epochs: Number(e.target.value) })} />
                </div>
              </>
            )}
            {kind === "prelabel" && (
              <div className="space-y-2">
                <Label htmlFor="confidence">Auto-accept above confidence</Label>
                <Input id="confidence" type="number" min={0.05} max={1} step={0.05} value={form.confidence} onChange={(e) => setForm({ ...rest, confidence: Number(e.target.value) })} />
              </div>
            )}
            {kind === "tidy" && (
              <p className="text-sm text-muted-foreground sm:col-span-2">
                Removes plate boxes that are not on a truck front, keeps the best plate per truck, and rejects
                images where no vehicle front is found. Images you reviewed are never changed.
              </p>
            )}
            {kind === "ingest" && (
              <div className="space-y-2 sm:col-span-2">
                <Label htmlFor="prefix">Folder</Label>
                <Input id="prefix" value={form.prefix} onChange={(e) => setForm({ ...rest, prefix: e.target.value })} />
              </div>
            )}
            <Button type="submit">
              <Play /> Start
            </Button>
            {(kind === "train" || kind === "train_ocr") && waiting !== null && waiting > 0 && (
              <p className="text-sm text-muted-foreground sm:col-span-2 lg:col-span-4" data-testid="pool-warning">
                Up to {waiting} checked picture{waiting === 1 ? " is" : "s are"} waiting. Starting a run takes them out of the pool for new golden and exam top-ups.
              </p>
            )}
            {(kind === "train" || kind === "train_ocr") && (
              <p className="text-sm text-muted-foreground sm:col-span-2 lg:col-span-4" data-testid="auto-train">
                {autoMin === null
                  ? "Training does not start by itself."
                  : `Training starts by itself for the plate and the front finder when ${autoMin} checked pictures are waiting, at most once a day. Candidates are never put into use by it.`}
              </p>
            )}
            {(kind === "train" || kind === "train_ocr") && (
              <p className="flex items-center gap-2 text-sm text-muted-foreground sm:col-span-2 lg:col-span-4">
                <Clock className="size-4" />
                Estimated time: about{" "}
                {formatDuration(estimateTrainingSeconds(jobs, form.task, form.epochs, kind))}{" "}
                (starting the GPU machine, training, then measuring on the golden set).
              </p>
            )}
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Jobs</CardTitle>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Id</TableHead>
                <TableHead>Kind</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="hidden sm:table-cell">Started</TableHead>
                <TableHead>Result</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {jobs.length === 0 && (
                <TableRow>
                  <TableCell colSpan={5} className="py-8 text-center text-muted-foreground">
                    No jobs yet.
                  </TableCell>
                </TableRow>
              )}
              {jobs.map((job) => (
                <TableRow key={job.id}>
                  <TableCell className="font-mono text-xs">{job.id}</TableCell>
                  <TableCell>{kindName(job)}</TableCell>
                  <TableCell>
                    <Badge variant={statusVariant(job.status)}>{job.status}</Badge>
                  </TableCell>
                  <TableCell className="hidden whitespace-nowrap text-xs text-muted-foreground sm:table-cell">{job.started_at ?? job.created_at}</TableCell>
                  <TableCell className="max-w-xs whitespace-normal break-words text-xs text-muted-foreground">
                    {jobOutcome(job) || "—"}
                    {Object.keys(job.result).length > 0 && (
                      <details>
                        <summary className="cursor-pointer">Raw result</summary>
                        <pre className="whitespace-pre-wrap">{JSON.stringify(job.result, null, 1)}</pre>
                      </details>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="text-base">Models</CardTitle>
          <CardDescription>A <Term term="candidate">candidate</Term> becomes the <Term term="champion">model in use</Term> only when it beats it on the <Term term="golden">golden set</Term>.</CardDescription>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Id</TableHead>
                <TableHead className="hidden sm:table-cell">Task</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="hidden sm:table-cell">Score on the golden set</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {models.map((model) => (
                <TableRow key={model.id}>
                  <TableCell className="font-mono text-xs">{model.id}</TableCell>
                  <TableCell className="hidden sm:table-cell">{modelLabel(model.task)}</TableCell>
                  <TableCell>
                    <Badge variant={statusVariant(model.status)}>{modelStatusName(model.status)}</Badge>
                  </TableCell>
                  <TableCell className="hidden sm:table-cell">{modelScore(model)}</TableCell>
                  <TableCell className="text-right">
                    {model.status === "candidate" && (
                      <div className="flex flex-col items-end gap-1">
                        <Button type="button" size="sm" variant="outline" onClick={() => void promote(model.id)}>
                          Promote
                        </Button>
                        {model.promotion && (
                          <span className="max-w-xs text-left text-xs text-muted-foreground">
                            {model.promotion.promoted ? "Ready to promote" : `Not yet: ${model.promotion.reasons.join("; ")}`}
                          </span>
                        )}
                      </div>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  );
}

const clock = (date: Date): string =>
  date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

function RunningJob({ job, now }: { job: JobRecord; now: Date }) {
  const e = estimate(job, now);
  const title = `${job.kind === "train" ? `Training the ${String(job.params["task"] ?? "").replace("_", " ")} model` : job.kind} (${job.id})`;
  return (
    <Card className="border-primary/30">
      <CardHeader>
        <CardTitle className="text-base">{title}</CardTitle>
        <CardDescription>
          {job.status === "queued" && "Waiting for a worker machine to start."}
          {job.attempts > 1 && ` Attempt ${job.attempts} of 3: the earlier machine was reclaimed by Google (spot machines can be).`}
          {e?.stage === "preparing" &&
            `Preparing: starting the machine and the data. Running for ${formatDuration(e.elapsedSeconds)}; the first epoch usually starts after about 4 min.`}
          {e && e.stage !== "preparing" && `Epoch ${e.done} of ${e.total}, about ${formatDuration(e.secondsPerStep ?? 0)} per epoch.`}
        </CardDescription>
      </CardHeader>
      {e && e.stage !== "preparing" && e.remainingSeconds !== null && e.finishAt !== null && (
        <CardContent className="space-y-3">
          <Progress value={e.percent} aria-label="Training progress" />
          <div className="grid gap-2 text-sm sm:grid-cols-3">
            <p>
              <span className="text-muted-foreground">Done</span> {e.percent}%
            </p>
            <p>
              <span className="text-muted-foreground">Running for</span> {formatDuration(e.elapsedSeconds)}
            </p>
            <p>
              <span className="text-muted-foreground">About</span> {formatDuration(e.remainingSeconds)}{" "}
              <span className="text-muted-foreground">left, finishing around</span> {clock(e.finishAt)}
            </p>
          </div>
          <p className="text-xs text-muted-foreground">
            The last 2 minutes are spent measuring the new model on the golden set and saving it.
          </p>
        </CardContent>
      )}
    </Card>
  );
}
