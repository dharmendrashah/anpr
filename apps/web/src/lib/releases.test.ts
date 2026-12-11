import { describe, expect, it } from "vitest";
import type { ModelRecord, ReleaseView } from "../api/types.gen";
import { candidatesOf, championOf, compareVersions, modelScore, newestVersion, suggestVersion, versionProblem } from "./releases";

const release = (version: string): ReleaseView => ({ version, notes: "", status: "released", created_at: "t", released_at: "t", withdrawn_at: null, pinned_to: [], is_current: false, models: {} });
const model = (over: Partial<ModelRecord>): ModelRecord => ({ id: "m", task: "plate", status: "champion", created_at: "t", dataset_version: null, metrics: null, ocr: null, front_exam: null, front_exam_ref: null, parent_id: null, weights_uri: "u", ...over });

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
