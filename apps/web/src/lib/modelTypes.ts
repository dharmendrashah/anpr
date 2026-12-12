/**
 * The four models, with one name each, in the order a vehicle goes through them.
 * The hub holds the full list (`/api/model-types`). A hub test checks these names against it.
 */
export const MODEL_TYPES = [
  { task: "truck_front", label: "Vehicle front finder", trial: false },
  { task: "plate", label: "Plate finder", trial: false },
  { task: "plate_digits", label: "Digit reader", trial: false },
  { task: "plate_ocr", label: "Digit and letter reader", trial: true },
] as const;

export type ModelTask = (typeof MODEL_TYPES)[number]["task"];

export const TRIAL_NOTE = "Trial. No gate runs it. The gates read plates with the Digit reader.";

export function modelLabel(task: string): string {
  return MODEL_TYPES.find((type) => type.task === task)?.label ?? task.replaceAll("_", " ");
}

export function isTrial(task: string): boolean {
  return MODEL_TYPES.some((type) => type.task === task && type.trial);
}

/** "Plate finder v6": the name and the number inside its type. */
export function modelVersionName(task: string, version: number): string {
  return `${modelLabel(task)} v${version}`;
}
