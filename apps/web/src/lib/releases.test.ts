import { describe, expect, it } from "vitest";
import type { ModelRecord, ModelTypeSummary, ModelView, ReleaseView } from "../api/types.gen";
import { allGatesProblem, candidatesOf, championOf, compareVersions, newestVersion, nextStep, proposeRelease, releaseWord, suggestVersion, versionProblem } from "./releases";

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
    expect(allGatesProblem({ ...release("1.1.0"), models: { truck_front: candidate, plate: ok, plate_digits: ok } })).toBe("The vehicle front finder in it is not chosen. Choose one on the Models page first.");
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
    expect(nextStep([], [model({ task: "plate", status: "candidate" })])).toContain("Choose it on the Models page");
    expect(nextStep([], [])).toContain("Nothing is waiting");
  });
});

describe("proposing a release", () => {
  const view = (id: string, version: number): ModelView => ({ id, version, released_in: [] }) as unknown as ModelView;
  const type = (task: string, label: string, over: Partial<ModelTypeSummary> = {}): ModelTypeSummary =>
    ({ task, label, in_bundle: true, chosen: null, on_gates: null, ...over }) as unknown as ModelTypeSummary;
  const file = (id: string) => ({ model_id: id, sha256: "a", size_bytes: 1, status: "champion" as const });
  const types = (over: Record<string, Partial<ModelTypeSummary>> = {}) => [
    type("truck_front", "Vehicle front finder", { chosen: view("f1", 1), on_gates: { release: "1.2.0", model_id: "f1", model_version: 1 }, ...over["truck_front"] }),
    type("plate", "Plate finder", { chosen: view("p2", 2), on_gates: { release: "1.2.0", model_id: "p1", model_version: 1 }, ...over["plate"] }),
    type("plate_digits", "Digit reader", { chosen: view("d1", 1), on_gates: { release: "1.2.0", model_id: "d1", model_version: 1 }, ...over["plate_digits"] }),
    type("plate_ocr", "Digit and letter reader", { in_bundle: false, chosen: view("o1", 1) }),
  ];
  const released = release("1.2.0");

  it("offers the next version with every chosen model and says what changed", () => {
    const proposal = proposeRelease(types(), [released]);
    expect(proposal).toEqual({
      kind: "create", version: "1.3.0", notes: "Plate finder v2 (was v1)", changes: ["Plate finder v2 (was v1)"],
      models: { truck_front: "f1", plate: "p2", plate_digits: "d1" },
    });
  });

  it("offers nothing when the gates run the chosen models, and ignores the trial reader", () => {
    const same = types({ plate: { on_gates: { release: "1.2.0", model_id: "p2", model_version: 2 } } });
    expect(proposeRelease(same, [released])).toEqual({ kind: "nothing", text: "The gates run the chosen models. Nothing to release." });
  });

  it("says which model has no chosen version when one is missing", () => {
    const proposal = proposeRelease(types({ plate: { chosen: null } }), [released]);
    expect(proposal).toEqual({ kind: "nothing", text: "The plate finder has no chosen model yet, so no release can be made." });
  });

  it("proposes a first release with no earlier release", () => {
    const first = types({ truck_front: { on_gates: null }, plate: { on_gates: null }, plate_digits: { on_gates: null } });
    const proposal = proposeRelease(first, []);
    expect(proposal.kind).toBe("create");
    if (proposal.kind === "create") expect(proposal.version).toBe("1.0.0");
  });

  it("shows an existing whole-fleet draft instead, fresh when it holds the chosen models and stale when not", () => {
    const draft = (plate: string): ReleaseView => ({ ...release("1.3.0"), status: "draft", models: { truck_front: file("f1"), plate: file(plate), plate_digits: file("d1") } });
    expect(proposeRelease(types(), [released, draft("p2")])).toMatchObject({ kind: "draft", stale: false });
    expect(proposeRelease(types(), [released, draft("p1")])).toMatchObject({ kind: "draft", stale: true });
  });

  it("does not take a pilot draft for the fleet draft", () => {
    const pilot: ReleaseView = { ...release("1.3.0"), status: "draft", pinned_to: ["gate-a"] };
    expect(proposeRelease(types(), [released, pilot]).kind).toBe("create");
  });
});
