import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router";
import type { JobBody, JobRecord, ModelTypeSummary } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Play } from "lucide-react";
import { RunningJob } from "../components/RunningJob";
import { isTrial, TRIAL_NOTE } from "../lib/modelTypes";
import { oneOf, useQueryState } from "../lib/urlState";
import { Term } from "../components/Term";
import { jobOutcome, kindName, modelScore, runVerdict } from "../lib/trainingWords";

const DATA_KINDS = ["tidy", "prelabel", "ingest"] as const;
// the data job form lives in the address, so a link opens it already set up
const TRAINING_DEFAULTS = { kind: "tidy" };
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

export const statusVariant = (status: string) =>
  status === "succeeded" || status === "champion" ? "default" : status === "failed" ? "destructive" : "secondary";

export function Training() {
  const api = useApi();
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [types, setTypes] = useState<ModelTypeSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [query, setQuery] = useQueryState(TRAINING_DEFAULTS);
  const kind = oneOf(query.kind, DATA_KINDS, "tidy");
  const [rest, setForm] = useState({ confidence: 0.7, prefix: "gs://anpr-hub-lh-jss/images/" });

  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 5000);
    return () => clearInterval(timer);
  }, []);

  const load = useCallback(async () => {
    try {
      const [j, t] = await Promise.all([api.jobs(), api.modelTypes()]);
      setJobs(j.items);
      setTypes(t.items);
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
      const created = await api.createJob(buildJob(kind, { ...rest, task: "plate", epochs: 50 }));
      setNotice(`Job ${created.job.id} started on ${created.worker}.`);
    } catch (e) {
      setError(message(e));
    }
    await load();
  };

  const field = "h-10 w-full rounded-md border border-input bg-background px-3 text-sm shadow-xs outline-none focus-visible:ring-2 focus-visible:ring-ring";

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">Training</h2>
        <p className="text-sm text-muted-foreground">The four models, in the order a vehicle goes through them. Open one to train it and to see how it compares. A model is chosen only when it scores better on the <Term term="golden">golden set</Term>.</p>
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
          <CardTitle className="text-base">Models</CardTitle>
        </CardHeader>
        <CardContent className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Model</TableHead>
                <TableHead>Chosen</TableHead>
                <TableHead>Newest run</TableHead>
                <TableHead>On the gates</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {types.map((type) => (
                <TableRow key={type.task}>
                  <TableCell>
                    <Link to={`/training/${type.task}`} className="font-medium underline-offset-4 hover:underline">{type.label}</Link>
                    <p className="text-xs text-muted-foreground">{isTrial(type.task) ? TRIAL_NOTE : type.does}</p>
                  </TableCell>
                  <TableCell className="text-sm">
                    {type.chosen ? (
                      <>
                        <span className="font-medium">v{type.chosen.version}</span>
                        <p className="text-xs text-muted-foreground">{modelScore(type.chosen)}</p>
                      </>
                    ) : (
                      <span className="text-muted-foreground">None yet</span>
                    )}
                  </TableCell>
                  <TableCell className="text-sm">
                    {type.newest_candidate ? <span className="font-medium">v{type.newest_candidate.version}: </span> : null}
                    {runVerdict(type.newest_candidate)}
                  </TableCell>
                  <TableCell className="text-sm">{gatesCell(type)}</TableCell>
                  <TableCell className="text-right">
                    {type.trained_here ? (
                      <Button asChild size="sm" variant="outline">
                        <Link to={`/training/${type.task}`}>Train</Link>
                      </Button>
                    ) : (
                      <span className="text-xs text-muted-foreground">Trained outside the hub for now</span>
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
          <CardTitle className="text-base">Data jobs</CardTitle>
          <CardDescription>Work on the pictures, not on a model. These run alone. Workers are spot VMs that delete themselves.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={start} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4 lg:items-end">
            <div className="space-y-2">
              <Label htmlFor="kind">Job</Label>
              <select id="kind" className={field} value={kind} onChange={(e) => setQuery({ kind: e.target.value })}>
                <option value="tidy">Tidy labels (reject images without a vehicle front)</option>
                <option value="prelabel">Pre-mark pictures with the AI</option>
                <option value="ingest">Get new pictures</option>
              </select>
            </div>
            {kind === "prelabel" && (
              <div className="space-y-2">
                <Label htmlFor="confidence">Auto-accept above confidence</Label>
                <Input id="confidence" type="number" min={0.05} max={1} step={0.05} value={rest.confidence} onChange={(e) => setForm({ ...rest, confidence: Number(e.target.value) })} />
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
                <Input id="prefix" value={rest.prefix} onChange={(e) => setForm({ ...rest, prefix: e.target.value })} />
              </div>
            )}
            <Button type="submit">
              <Play /> Start
            </Button>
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
    </div>
  );
}

function gatesCell(type: ModelTypeSummary) {
  if (!type.in_bundle) return <span className="text-muted-foreground">Not in a release. No gate runs it yet.</span>;
  if (type.on_gates === null) return <span className="text-muted-foreground">Nothing released</span>;
  const held = type.on_gates;
  return (
    <>
      <span className="font-medium">{held.model_version === null ? "a removed model" : `v${held.model_version}`}</span> in release {held.release}
      {type.chosen_not_released && <p className="text-xs text-amber-600">A newer model is chosen but not released.</p>}
    </>
  );
}
