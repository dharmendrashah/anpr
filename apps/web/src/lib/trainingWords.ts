import type { JobRecord, ModelRecord, ModelView } from "../api/types.gen";
import { modelLabel } from "./modelTypes";

const KIND_NAME: Record<string, string> = {
  train: "Train a finder",
  train_ocr: "Train the digit and letter reader",
  train_digits: "Train the digit reader",
  rescore: "Measure versions again",
  tidy: "Tidy labels",
  prelabel: "Pre-mark pictures",
  ingest: "Get new pictures",
};

export function kindName(job: JobRecord): string {
  if (job.kind === "train") {
    const task = job.params["task"];
    return typeof task === "string" ? `Train the ${modelLabel(task).toLowerCase()}` : KIND_NAME["train"] ?? job.kind;
  }
  if (job.kind === "rescore") {
    const task = job.params["task"];
    return typeof task === "string" ? `Measure the ${modelLabel(task).toLowerCase()} again` : KIND_NAME["rescore"] ?? job.kind;
  }
  return KIND_NAME[job.kind] ?? job.kind;
}

const STATUS_NAME: Record<string, string> = { champion: "Chosen", candidate: "Candidate", retired: "Replaced" };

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
  if (promote === true) return " It beat the chosen model on the golden set and can be promoted.";
  return why ? ` Not better than the chosen model: ${why}.` : " Not better than the chosen model.";
}

function chosenByItself(verdict: unknown): string {
  if (typeof verdict !== "object" || verdict === null) return "";
  if (Reflect.get(verdict, "promoted") === true) return " It was promoted by the run.";
  const reasons: unknown = Reflect.get(verdict, "reasons");
  const why = Array.isArray(reasons) ? reasons.filter((r): r is string => typeof r === "string").join("; ") : "";
  return why ? ` Not promoted by the run: ${why}.` : " Not promoted by the run.";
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
    if (job.kind === "rescore") {
      const done = Array.isArray(r["rescored"]) ? r["rescored"].length : null;
      const skipped = typeof r["skipped"] === "object" && r["skipped"] !== null ? Object.keys(r["skipped"]).length : 0;
      return sentence([count(done, "version measured again", "versions measured again"), skipped > 0 ? count(skipped, "left as it was", "left as they were") : null, count(number(r["images"]), "golden picture used", "golden pictures used")]);
    }
    const id = r["model_id"];
    if (typeof id !== "string") return "";
    const score = number(r["map50_95"]);
    const digits = job.kind === "train_digits" ? number(r["exact"]) : null;
    const scored =
      score !== null ? `, scored ${score.toFixed(3)}` : digits !== null ? `, ${Math.round(digits * 100)}% of digits read exactly` : "";
    return `New model ${id}${scored}.${gateWords(r["gate"])}${chosenByItself(r["auto_promote"])}`;
  })();
  return said || job.message || "";
}

/** How good a model is, in the units of its type: a finder score, or the share of plates or digits read exactly. */
export function modelScore(model: ModelRecord): string {
  if (model.ocr) {
    const pct = (value: number) => `${Math.round(value * 100)}%`;
    if (model.task === "plate_digits") return `${pct(model.ocr.exact)} of digits read exactly`;
    return `${pct(model.ocr.exact)} of plates exact (digits ${pct(model.ocr.digits_exact)}, letters ${pct(model.ocr.letters_exact)})`;
  }
  return model.metrics ? `Score ${model.metrics.map50_95.toFixed(3)}` : "No score yet";
}

/** What the newest run came to, in one phrase for the table of models. */
export function runVerdict(candidate: ModelView | null): string {
  if (candidate === null) return "No run waiting";
  if (!candidate.metrics && !candidate.ocr) return "Not scored yet";
  return candidate.promotion?.promoted ? "Better than the chosen model" : "Not better yet";
}
