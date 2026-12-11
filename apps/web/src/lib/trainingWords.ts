import type { JobRecord, ModelRecord } from "../api/types.gen";

const TASK_NAME: Record<string, string> = {
  truck_front: "truck front finder",
  plate: "plate finder",
  plate_ocr: "plate reader",
  plate_digits: "digit reader",
};

export function taskName(task: string): string {
  return TASK_NAME[task] ?? task.replace("_", " ");
}

const KIND_NAME: Record<string, string> = {
  train: "Train a finder",
  train_ocr: "Train the plate reader",
  tidy: "Tidy labels",
  prelabel: "Pre-mark pictures",
  ingest: "Get new pictures",
};

export function kindName(job: JobRecord): string {
  if (job.kind === "train") {
    const task = job.params["task"];
    return typeof task === "string" ? `Train the ${taskName(task)}` : KIND_NAME["train"] ?? job.kind;
  }
  return KIND_NAME[job.kind] ?? job.kind;
}

const STATUS_NAME: Record<string, string> = { champion: "In use", candidate: "Candidate", retired: "Retired" };

export function modelStatusName(status: string): string {
  return STATUS_NAME[status] ?? status;
}

const number = (value: unknown): number | null => (typeof value === "number" ? value : null);
const count = (value: number | null, one: string, many = `${one}s`): string | null =>
  value === null ? null : `${value} ${value === 1 ? one : many}`;
const sentence = (parts: (string | null)[]): string => {
  const kept = parts.filter((part): part is string => part !== null);
  return kept.length === 0 ? "" : `${kept.join(", ")}.`;
};

function gateWords(gate: unknown): string {
  if (typeof gate !== "object" || gate === null) return "";
  const promote: unknown = Reflect.get(gate, "promote");
  const reasons: unknown = Reflect.get(gate, "reasons");
  const why = Array.isArray(reasons) ? reasons.filter((r): r is string => typeof r === "string").join("; ") : "";
  if (promote === true) return " It beat the model in use on the golden set and can be promoted.";
  return why ? ` Not better than the model in use: ${why}.` : " Not better than the model in use.";
}

/** One sentence on what a finished job did. It reads only keys the job handlers write, else the message. */
export function jobOutcome(job: JobRecord): string {
  const r = job.result;
  const said = (() => {
    if (job.kind === "ingest") {
      return sentence([count(number(r["added"]), "picture added", "pictures added"), count(number(r["existing"]), "already known", "already known"), count(number(r["failed"]), "failed", "failed")]);
    }
    if (job.kind === "tidy") {
      return sentence([count(number(r["checked"]), "picture checked", "pictures checked"), count(number(r["changed"]), "changed", "changed"), count(number(r["rejected"]), "rejected", "rejected")]);
    }
    if (job.kind === "prelabel") {
      return sentence([count(number(r["proposed"]), "picture proposed", "pictures proposed"), count(number(r["auto_accepted"]), "accepted by the AI", "accepted by the AI"), count(number(r["failed"]), "failed", "failed")]);
    }
    const id = r["model_id"];
    if (typeof id !== "string") return "";
    const score = number(r["map50_95"]);
    const scored = score === null ? "" : `, scored ${score.toFixed(3)}`;
    return `New model ${id}${scored}.${gateWords(r["gate"])}`;
  })();
  return said || job.message || "";
}

/** How good a model is, in the units of its kind: mAP for a finder, whole plates read for the reader. */
export function modelScore(model: ModelRecord): string {
  if (model.ocr) {
    const pct = (value: number) => `${Math.round(value * 100)}%`;
    return `${pct(model.ocr.exact)} of plates exact (digits ${pct(model.ocr.digits_exact)}, letters ${pct(model.ocr.letters_exact)})`;
  }
  return model.metrics ? `mAP50-95 ${model.metrics.map50_95.toFixed(3)}` : "—";
}
