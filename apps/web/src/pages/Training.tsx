import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { JobBody, JobRecord, ModelRecord } from "../api/types.gen";
import { useApi } from "../ApiContext";

const TASKS = ["plate", "truck_front"] as const;
type Kind = JobBody["kind"];

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

export function buildJob(kind: Kind, form: { task: string; epochs: number; confidence: number; prefix: string }): JobBody {
  if (kind === "ingest") return { kind, params: { prefix: form.prefix } };
  if (kind === "prelabel") {
    return { kind, params: { device: "0", auto_accept_min_confidence: form.confidence } };
  }
  return { kind, params: { task: form.task, epochs: form.epochs } };
}

export function Training() {
  const api = useApi();
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [models, setModels] = useState<ModelRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [kind, setKind] = useState<Kind>("train");
  const [form, setForm] = useState({ task: "plate", epochs: 50, confidence: 0.7, prefix: "gs://anpr-hub-lh-jss/images/" });

  const load = useCallback(async () => {
    try {
      const [j, m] = await Promise.all([api.jobs(), api.models()]);
      setJobs(j.items);
      setModels(m.items);
    } catch (e) {
      setError(message(e));
    }
  }, [api]);

  useEffect(() => {
    void load();
    const timer = setInterval(() => void load(), 15000);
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

  return (
    <div className="space-y-8">
      {error && <p role="alert" className="rounded bg-red-900/60 p-2 text-sm text-red-100">{error}</p>}
      {notice && <p role="status" className="rounded bg-slate-800 p-2 text-sm">{notice}</p>}

      <section>
        <h2 className="mb-2 text-lg font-medium">Start a job</h2>
        <form onSubmit={start} className="flex flex-wrap items-end gap-3 text-sm">
          <label>
            <span className="mb-1 block text-slate-400">Kind</span>
            <select className="rounded bg-slate-800 p-2" value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
              <option value="train">Train a model</option>
              <option value="prelabel">AI pre-label images</option>
              <option value="ingest">Import images</option>
            </select>
          </label>
          {kind === "train" && (
            <>
              <label>
                <span className="mb-1 block text-slate-400">Task</span>
                <select className="rounded bg-slate-800 p-2" value={form.task} onChange={(e) => setForm({ ...form, task: e.target.value })}>
                  {TASKS.map((t) => (
                    <option key={t}>{t}</option>
                  ))}
                </select>
              </label>
              <label>
                <span className="mb-1 block text-slate-400">Epochs</span>
                <input className="w-20 rounded bg-slate-800 p-2" type="number" min={1} value={form.epochs} onChange={(e) => setForm({ ...form, epochs: Number(e.target.value) })} />
              </label>
            </>
          )}
          {kind === "prelabel" && (
            <label>
              <span className="mb-1 block text-slate-400">Auto-accept above confidence</span>
              <input className="w-24 rounded bg-slate-800 p-2" type="number" min={0.05} max={1} step={0.05} value={form.confidence} onChange={(e) => setForm({ ...form, confidence: Number(e.target.value) })} />
            </label>
          )}
          {kind === "ingest" && (
            <label>
              <span className="mb-1 block text-slate-400">Folder</span>
              <input className="w-96 rounded bg-slate-800 p-2" value={form.prefix} onChange={(e) => setForm({ ...form, prefix: e.target.value })} />
            </label>
          )}
          <button className="rounded bg-emerald-600 px-4 py-2 font-medium" type="submit">Start</button>
        </form>
      </section>

      <section>
        <h2 className="mb-2 text-lg font-medium">Jobs</h2>
        <table className="w-full text-left text-sm">
          <thead className="text-slate-400">
            <tr><th>Id</th><th>Kind</th><th>Status</th><th>Started</th><th>Result</th></tr>
          </thead>
          <tbody>
            {jobs.map((job) => (
              <tr key={job.id} className="border-t border-slate-800 align-top">
                <td className="font-mono">{job.id}</td>
                <td>{job.kind}</td>
                <td>{job.status}</td>
                <td>{job.started_at ?? job.created_at}</td>
                <td className="text-xs text-slate-400">{job.message || JSON.stringify(job.result)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section>
        <h2 className="mb-2 text-lg font-medium">Models</h2>
        <table className="w-full text-left text-sm">
          <thead className="text-slate-400">
            <tr><th>Id</th><th>Task</th><th>Status</th><th>mAP50-95</th><th></th></tr>
          </thead>
          <tbody>
            {models.map((model) => (
              <tr key={model.id} className="border-t border-slate-800">
                <td className="font-mono">{model.id}</td>
                <td>{model.task}</td>
                <td>{model.status}</td>
                <td>{model.metrics ? model.metrics.map50_95.toFixed(3) : "—"}</td>
                <td>
                  {model.status === "candidate" && (
                    <button type="button" className="rounded bg-slate-800 px-2 py-1" onClick={() => void promote(model.id)}>
                      Promote
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
