import type { ImageView, ModelTypeSummary, ModelView } from "../api/types.gen";
import { HUB_CLASSES } from "../api/classes.gen";
import { boxName } from "./review";
import { MODEL_TYPES, modelLabel } from "./modelTypes";

/** The models the golden set tests, in the order a vehicle goes through them. The trial is left out. */
export const TESTED = MODEL_TYPES.filter((type) => !type.trial);

const classId = (name: string): number => HUB_CLASSES.findIndex((known) => known === name);

const DIGIT_PLATE = /^\d{3,5}[A-Z]{0,3}$/;

/** The models a golden picture tests: the front finder needs a front box, the plate finder a plate box, the digit reader typed digits. */
export function testedBy(image: ImageView): string[] {
  const has = (name: string) => image.annotations.some((box) => box.class_id === classId(name));
  const tests: string[] = [];
  if (has("truck_front")) tests.push("truck_front");
  if (has("plate")) tests.push("plate");
  if (image.plate_text !== null && DIGIT_PLATE.test(image.plate_text)) tests.push("plate_digits");
  return tests;
}

const SHORT: Record<string, string> = { truck_front: "Front", plate: "Plate", plate_digits: "Digits" };

export const shortName = (task: string): string => SHORT[task] ?? modelLabel(task);

const KIND: Record<string, string> = {
  red: "Red plates",
  white: "White or washed-out plates",
  green: "Green plates",
  yellow: "Yellow plates",
  other: "Other colours",
};
const SHARPNESS: Record<string, string> = { sharp: "Sharp pictures", medium: "Medium pictures", blurry: "Blurry pictures" };

interface Part {
  text: string;
  images: number | null;
}

const percent = (value: number): string => `${(value * 100).toFixed(0)}%`;

/** How one model did on each part of its golden set, by the name of the part. */
function partsOf(model: ModelView | null): Map<string, Part> {
  const parts = new Map<string, Part>();
  if (model === null) return parts;
  if (model.metrics) {
    for (const [name, score] of Object.entries(model.metrics.per_class_map50_95)) {
      parts.set(`${boxName(classId(name))} boxes`, { text: score.toFixed(3), images: null });
    }
  }
  if (model.ocr) {
    for (const [name, bucket] of Object.entries(model.ocr.by_group)) {
      parts.set(KIND[name] ?? name, { text: percent(bucket.exact), images: bucket.images });
    }
    for (const [name, bucket] of Object.entries(model.ocr.by_blur)) {
      parts.set(SHARPNESS[name] ?? name, { text: percent(bucket.exact), images: bucket.images });
    }
    if (model.ocr.live_exact !== null) {
      parts.set("Newest passes the backend confirmed", { text: percent(model.ocr.live_exact), images: model.ocr.live_images });
    }
  }
  return parts;
}

export interface PartRow {
  task: string;
  part: string;
  /** Pictures behind the number, when the score is a share of pictures. */
  images: number | null;
  chosen: string;
  candidate: string;
}

/** One row for each part of each tested model: the chosen version's score next to the newest run's. */
export function partRows(types: readonly ModelTypeSummary[]): PartRow[] {
  const rows: PartRow[] = [];
  for (const { task } of TESTED) {
    const type = types.find((t) => t.task === task);
    if (!type) continue;
    const chosen = partsOf(type.chosen);
    const candidate = partsOf(type.newest_candidate);
    for (const part of new Set([...chosen.keys(), ...candidate.keys()])) {
      const mine = chosen.get(part);
      const other = candidate.get(part);
      rows.push({
        task,
        part,
        images: mine?.images ?? other?.images ?? null,
        chosen: mine?.text ?? "—",
        candidate: other?.text ?? "—",
      });
    }
  }
  return rows;
}

/** The golden set a score was measured on, short enough to compare by eye. */
export const goldenVersionOf = (model: ModelView | null): string | null =>
  (model?.metrics?.golden_version ?? model?.ocr?.golden_version ?? null)?.slice(0, 8) ?? null;

/** How many pictures the model was scored on. */
export const scoredOn = (model: ModelView | null): number | null => model?.metrics?.images ?? model?.ocr?.images ?? null;
