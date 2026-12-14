import { describe, expect, it } from "vitest";
import type { JobRecord } from "../api/types.gen";
import { jobOutcome, kindName, modelStatusName } from "./trainingWords";

function job(kind: string, result: Record<string, unknown>, message = "", params: Record<string, unknown> = {}): JobRecord {
  return {
    id: "j", kind, status: "succeeded", params, created_at: "2026-12-04T00:00:00Z", started_at: null, finished_at: null,
    message, result, attempts: 1, launched_at: null, progress: null,
  } as unknown as JobRecord;
}

describe("jobOutcome", () => {
  it("says what a training run produced and why it was not promoted", () => {
    const text = jobOutcome(job("train", { model_id: "plate-1", map50_95: 0.5371, gate: { promote: false, reasons: ["gain too small"] } }));
    expect(text).toBe("New model plate-1, scored 0.537. Not better than the chosen model: gain too small.");
  });

  it("says how many digits the digit reader got right and names its job", () => {
    const run = job("train_digits", { model_id: "d-1", exact: 0.8, gate: { promote: false, reasons: ["gain too small"] } });
    expect(jobOutcome(run)).toBe("New model d-1, 80% of digits read exactly. Not better than the chosen model: gain too small.");
    expect(kindName(run)).toBe("Train the digit reader");
  });

  it("says how many versions a measure again covered, and names its job", () => {
    const run = job("rescore", { rescored: ["a", "b"], skipped: { c: "x" }, images: 258 }, "", { task: "plate_digits" });
    expect(jobOutcome(run)).toBe("2 versions measured again, 1 left as it was, 258 golden pictures used.");
    expect(kindName(run)).toBe("Measure the digit reader again");
  });

  it("says a better model can be promoted", () => {
    expect(jobOutcome(job("train", { model_id: "p", map50_95: 0.6, gate: { promote: true, reasons: [] } }))).toContain("can be promoted");
  });

  it("says whether the run chose its own result", () => {
    const run = (auto: object) => jobOutcome(job("train", { model_id: "p", map50_95: 0.6, gate: { promote: true, reasons: [] }, auto_promote: auto }));
    expect(run({ promoted: true, reasons: [] })).toContain("It was promoted by the run.");
    expect(run({ promoted: false, reasons: ["gain too small"] })).toContain("Not promoted by the run: gain too small.");
  });

  it("describes the data jobs from the keys their handlers write", () => {
    expect(jobOutcome(job("ingest", { added: 12, existing: 1, failed: 0 }))).toBe("12 pictures added, 1 already known, 0 failed.");
    expect(jobOutcome(job("tidy", { checked: 1, changed: 0, rejected: 0 }))).toBe("1 picture checked, 0 changed, 0 rejected.");
    expect(jobOutcome(job("prelabel", { proposed: 5, auto_accepted: 2, failed: 0 }))).toBe("5 pictures proposed, 2 accepted by the AI, 0 failed.");
  });

  it("falls back to the message when the result has no known keys", () => {
    expect(jobOutcome(job("train", {}, "worker lost"))).toBe("worker lost");
  });
});

describe("names", () => {
  it("names a training run by its task and a model by its status", () => {
    expect(kindName(job("train", {}, "", { task: "truck_front" }))).toBe("Train the vehicle front finder");
    expect(modelStatusName("champion")).toBe("Chosen");
    expect(modelStatusName("retired")).toBe("Replaced");
  });
});
