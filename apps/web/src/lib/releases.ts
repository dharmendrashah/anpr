import type { ModelRecord, ReleaseView } from "../api/types.gen";

/** The tasks every release needs a model for, in the order a vehicle goes through them. */
export const BUNDLE_TASKS = ["truck_front", "plate", "plate_digits"] as const;
export type BundleTask = (typeof BUNDLE_TASKS)[number];

export const TASK_LABEL: Record<BundleTask, string> = {
  truck_front: "Vehicle front finder",
  plate: "Number plate finder",
  plate_digits: "Plate digit reader",
};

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

/** One line about how good a model is, from whatever was measured on the golden set. */
export function modelScore(model: ModelRecord): string {
  if (model.metrics) return `mAP50-95 ${model.metrics.map50_95.toFixed(3)}`;
  if (model.ocr) return `${Math.round(model.ocr.exact * 100)}% exact on ${model.ocr.images} golden plates`;
  return "not measured";
}
