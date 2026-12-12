import { describe, expect, it } from "vitest";
import type { ModelRecord, ReleaseView } from "../api/types.gen";
import { allGatesProblem, candidatesOf, championOf, compareVersions, modelScore, newestVersion, nextStep, releaseWord, suggestVersion, versionProblem } from "./releases";

const release = (version: string): ReleaseView => ({ version, notes: "", status: "released", created_at: "t", released_at: "t", withdrawn_at: null, pinned_to: [], is_current: false, models: {} });
const model = (over: Partial<ModelRecord>): ModelRecord => ({ id: "m", task: "plate", status: "champion", created_at: "t", dataset_version: null, metrics: null, ocr: null, front_exam: null, front_exam_ref: null, promoted_at: null, promoted_by: null, parent_id: null, weights_uri: "u", ...over });

describe("versions", () => {
  it("compare by number, not by text", () => {
    expect(compareVersions("1.10.0", "1.9.0")).toBeGreaterThan(0);
    expect(compareVersions("1.0.0", "1.0.0")).toBe(0);
    expect(compareVersions("2.0.0", "1.99.99")).toBeGreaterThan(0);
    expect(compareVersions("nonsense", "1.0.0")).toBe(0);
  });

  it("finds the newest and suggests the next minor step, starting at 1.0.0", () => {
    expect(newestVersion([])).toBeNull();
    expect(suggestVersion([])).toBe("1.0.0");
    expect(newestVersion([release("1.2.0"), release("1.10.0"), release("1.9.0")])).toBe("1.10.0");
    expect(suggestVersion([release("1.2.0"), release("1.10.3")])).toBe("1.11.0");
  });

  it("explains why a version is refused", () => {
    const releases = [release("1.2.0")];
    expect(versionProblem("1.3.0", releases)).toBeNull();
    expect(versionProblem("1.2.0", releases)).toBe("Must be higher than 1.2.0");
    expect(versionProblem("1.1.9", releases)).toBe("Must be higher than 1.2.0");
    expect(versionProblem("1.2", releases)).toBe("Use three numbers such as 1.4.0");
    expect(versionProblem("v1.3.0", releases)).toBe("Use three numbers such as 1.4.0");
    expect(versionProblem("1.0.0", [])).toBeNull();
  });
});

describe("choosing models", () => {
  const models = [model({ id: "a", status: "retired" }), model({ id: "b" }), model({ id: "c", status: "candidate" }), model({ id: "d", task: "truck_front", status: "candidate" })];
  it("takes the champion of the task and counts the candidates waiting", () => {
    expect(championOf(models, "plate")?.id).toBe("b");
    expect(championOf(models, "truck_front")).toBeNull();
    expect(candidatesOf(models, "plate").map((m) => m.id)).toEqual(["c"]);
  });
  it("describes how good a model is from what was measured", () => {
    expect(modelScore(model({ metrics: { golden_version: "g", images: 10, map50: 0.9, map50_95: 0.5372, per_class_map50_95: {} } }))).toBe("mAP50-95 0.537");
    expect(modelScore(model({ ocr: { golden_version: "g", images: 150, exact: 0.8, digits_exact: 0.8, letters_exact: 0, char_accuracy: 0, by_blur: {}, sure_reads: 0, sure_exact: 0 } }))).toBe("80% exact on 150 golden plates");
    expect(modelScore(model({}))).toBe("not measured");
  });
});

describe("release words", () => {
  const pilot = (version: string, gate: string, over: Partial<ReleaseView> = {}): ReleaseView => ({ ...release(version), pinned_to: [gate], ...over });

  it("names each state", () => {
    const all = [release("1.0.0"), { ...release("1.1.0"), is_current: true }, pilot("1.2.0", "a"), { ...release("1.3.0"), status: "draft" as const }, { ...release("1.4.0"), status: "withdrawn" as const }];
    expect(all.map((r) => releaseWord(r, all))).toEqual(["Replaced", "On all gates", "On one gate", "Draft", "Withdrawn"]);
  });

  it("keeps only the newest released pilot of a gate as on one gate, and a withdrawn one does not replace it", () => {
    const old = pilot("1.1.0", "a");
    const newer = pilot("1.2.0", "a");
    const other = pilot("1.3.0", "b");
    expect([old, newer, other].map((r) => releaseWord(r, [old, newer, other]))).toEqual(["Replaced", "On one gate", "On one gate"]);
    const withdrawn = pilot("1.2.0", "a", { status: "withdrawn" });
    expect(releaseWord(old, [old, withdrawn])).toBe("On one gate");
  });

  it("says which models stand in the way of going to all gates", () => {
    const ok = { model_id: "m", sha256: "a", size_bytes: 1, status: "champion" as const };
    expect(allGatesProblem({ ...release("1.1.0"), models: { truck_front: ok, plate: ok, plate_digits: ok } })).toBeNull();
    const candidate = { ...ok, status: "candidate" as const };
    expect(allGatesProblem({ ...release("1.1.0"), models: { truck_front: candidate, plate: ok, plate_digits: ok } })).toBe("The vehicle front finder must be promoted first (Training page).");
    expect(allGatesProblem({ ...release("1.1.0"), models: { truck_front: ok, plate: candidate } })).toContain("digit reader");
  });
});

describe("next step", () => {
  const passed = { passed: true } as unknown as ModelRecord["front_exam"];
  it("follows the draft, then the pilot, then a passed front finder, then candidates", () => {
    const draft = { ...release("1.1.0"), status: "draft" as const };
    expect(nextStep([draft], [])).toContain("is a draft");
    const pilot = { ...release("1.2.0"), pinned_to: ["gate-a"] };
    expect(nextStep([pilot], [])).toContain("Pilot 1.2.0 is on gate-a");
    expect(nextStep([], [model({ task: "truck_front", status: "candidate", front_exam: passed })])).toContain("passed the exam");
    expect(nextStep([], [model({ task: "plate", status: "candidate" })])).toContain("Promote one");
    expect(nextStep([], [])).toContain("Nothing is waiting");
  });
});
