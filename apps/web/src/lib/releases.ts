import type { ModelRecord, ModelTypeSummary, ReleaseView } from "../api/types.gen";
import { modelLabel } from "./modelTypes";

/** The tasks every release needs a model for, in the order a vehicle goes through them. */
export const BUNDLE_TASKS = ["truck_front", "plate", "plate_digits"] as const;
export type BundleTask = (typeof BUNDLE_TASKS)[number];

export const VERSION_PATTERN = /^(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})$/;

export function parseVersion(version: string): [number, number, number] | null {
  const match = VERSION_PATTERN.exec(version);
  if (!match) return null;
  return [Number(match[1]), Number(match[2]), Number(match[3])];
}

export function compareVersions(a: string, b: string): number {
  const left = parseVersion(a);
  const right = parseVersion(b);
  if (!left || !right) return 0;
  for (let i = 0; i < 3; i++) {
    const difference = (left[i] ?? 0) - (right[i] ?? 0);
    if (difference !== 0) return difference;
  }
  return 0;
}

export function newestVersion(releases: ReleaseView[]): string | null {
  return releases.reduce<string | null>((best, r) => (best === null || compareVersions(r.version, best) > 0 ? r.version : best), null);
}

/** A new set of models is a MINOR step: 1.4.2 becomes 1.5.0. The very first release is 1.0.0. */
export function suggestVersion(releases: ReleaseView[]): string {
  const newest = newestVersion(releases);
  const parts = newest ? parseVersion(newest) : null;
  return parts ? `${parts[0]}.${parts[1] + 1}.0` : "1.0.0";
}

/** The version must be well formed and higher than every earlier one (the hub checks this too). */
export function versionProblem(version: string, releases: ReleaseView[]): string | null {
  if (!VERSION_PATTERN.test(version)) return "Use three numbers such as 1.4.0";
  const newest = newestVersion(releases);
  if (newest !== null && compareVersions(version, newest) <= 0) return `Must be higher than ${newest}`;
  return null;
}

export function championOf(models: ModelRecord[], task: BundleTask): ModelRecord | null {
  return models.find((m) => m.task === task && m.status === "champion") ?? null;
}

export function candidatesOf(models: ModelRecord[], task: BundleTask): ModelRecord[] {
  return models.filter((m) => m.task === task && m.status === "candidate");
}

export type ReleaseWord = "Draft" | "On one gate" | "On all gates" | "Replaced" | "Withdrawn";

/** The release's state in words. A pilot is "On one gate" only while it is the newest released pilot for its gate. */
export function releaseWord(release: ReleaseView, all: ReleaseView[]): ReleaseWord {
  if (release.status === "draft") return "Draft";
  if (release.status === "withdrawn") return "Withdrawn";
  const gate = release.pinned_to[0];
  if (gate === undefined) return release.is_current ? "On all gates" : "Replaced";
  const newerPilot = all.some((r) => r.status === "released" && r.pinned_to[0] === gate && compareVersions(r.version, release.version) > 0);
  return newerPilot ? "Replaced" : "On one gate";
}

/** Why a release cannot go to every gate yet, or null when every model in it is in use as a champion. */
export function allGatesProblem(release: ReleaseView): string | null {
  const behind = BUNDLE_TASKS.filter((task) => release.models[task]?.status !== "champion");
  if (behind.length === 0) return null;
  return `The ${behind.map((task) => modelLabel(task).toLowerCase()).join(" and ")} in it ${behind.length === 1 ? "is" : "are"} not chosen. Choose ${behind.length === 1 ? "one" : "them"} on the Models page first.`;
}

/** A front finder that has not been promoted but passed the exam may be piloted on one gate. */
export function pilotFrontFinders(models: ModelRecord[]): ModelRecord[] {
  return models.filter((m) => m.task === "truck_front" && (m.status === "champion" || (m.status === "candidate" && m.front_exam?.passed === true)));
}

/** One sentence on which track the next step belongs to, from what is released and what passed. */
export function nextStep(releases: ReleaseView[], models: ModelRecord[]): string {
  const pilots = releases.filter((r) => releaseWord(r, releases) === "On one gate");
  const draft = releases.find((r) => r.status === "draft");
  if (draft) return `Release ${draft.version} is a draft. Release it, or discard it.`;
  const first = pilots[0];
  if (first) return `Pilot ${first.version} is on ${first.pinned_to.join(", ")}. Watch it below, then press To all gates, or withdraw it.`;
  if (pilotFrontFinders(models).some((m) => m.status === "candidate")) return "A front finder passed the exam. Tick Pilot on one gate to try it on one gate.";
  if (BUNDLE_TASKS.some((task) => candidatesOf(models, task).length > 0)) return "A new model is waiting. Choose it on the Models page, then make a release for every gate.";
  return "Nothing is waiting. Make a release when a chosen model changes.";
}

export type Proposal =
  | { kind: "nothing"; text: string }
  | { kind: "create"; version: string; notes: string; models: Record<string, string>; changes: string[] }
  | { kind: "draft"; release: ReleaseView; stale: boolean };

/** A draft for every gate is out of date when a model in it is no longer the chosen one. */
export function draftIsStale(draft: ReleaseView, types: ModelTypeSummary[]): boolean {
  return types.some((type) => type.in_bundle && (type.chosen === null || draft.models[type.task]?.model_id !== type.chosen.id));
}

/** What to do next for the whole fleet: finish a draft, make one from the chosen models, or leave things as they are. */
export function proposeRelease(types: ModelTypeSummary[], releases: ReleaseView[]): Proposal {
  const bundle = types.filter((type) => type.in_bundle);
  const draft = releases.find((r) => r.status === "draft" && r.pinned_to.length === 0);
  if (draft) {
    return { kind: "draft", release: draft, stale: draftIsStale(draft, types) };
  }
  const missing = bundle.find((type) => type.chosen === null);
  if (missing) return { kind: "nothing", text: `The ${missing.label.toLowerCase()} has no chosen model yet, so no release can be made.` };
  const models: Record<string, string> = {};
  const changes: string[] = [];
  for (const type of bundle) {
    if (type.chosen === null || type.on_gates?.model_id === type.chosen.id) continue;
    models[type.task] = type.chosen.id;
    const was = type.on_gates?.model_version;
    changes.push(`${type.label} v${type.chosen.version}${was === null || was === undefined ? "" : ` (was v${was})`}`);
  }
  if (changes.length === 0) return { kind: "nothing", text: "The gates run the chosen models. Nothing to release." };
  for (const type of bundle) if (type.chosen !== null) models[type.task] = type.chosen.id;
  return { kind: "create", version: suggestVersion(releases), notes: changes.join("; "), models, changes };
}
