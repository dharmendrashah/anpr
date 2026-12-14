import { describe, expect, it } from "vitest";
import type { ModelTypeSummary, ModelView } from "../api/types.gen";
import { reviewImage } from "../reviewFixtures";
import { goldenVersionOf, partRows, scoredOn, shortName, testedBy } from "./golden";

const box = (class_id: number) => ({ class_id, box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.2 }, confidence: 1, origin: "human" as const });

describe("testedBy", () => {
  it("names the models a golden picture can test", () => {
    const image = reviewImage("a", { annotations: [box(1), box(0)], plate_text: "1871" });
    expect(testedBy(image)).toEqual(["truck_front", "plate", "plate_digits"]);
  });

  it("leaves out what the picture lacks", () => {
    expect(testedBy(reviewImage("a", { annotations: [box(1)], plate_text: null }))).toEqual(["truck_front"]);
    expect(testedBy(reviewImage("a", { annotations: [box(0)], plate_text: "12" }))).toEqual(["plate"]);
    expect(testedBy(reviewImage("a", { annotations: [], plate_text: "1871" }))).toEqual(["plate_digits"]);
  });

  it("counts a plate with letters", () => {
    expect(testedBy(reviewImage("a", { annotations: [], plate_text: "283KH" }))).toEqual(["plate_digits"]);
  });
});

const model = (over: Partial<ModelView>): ModelView =>
  ({ id: "m", task: "plate", version: 1, metrics: null, ocr: null, ...over }) as unknown as ModelView;
const type = (task: string, chosen: ModelView | null, newest: ModelView | null): ModelTypeSummary =>
  ({ task, chosen, newest_candidate: newest }) as unknown as ModelTypeSummary;
const ocr = { golden_version: "abcdef123456", images: 193, exact: 0.8, digits_exact: 0.8, letters_exact: 0, char_accuracy: 0, sure_reads: 0, sure_exact: 0, live_version: "l", live_images: 60, live_exact: 0.9, by_blur: { sharp: { images: 100, exact: 0.9 } }, by_group: { green: { images: 3, exact: 0.33 }, red: { images: 160, exact: 0.88 } } };

describe("partRows", () => {
  it("puts the chosen version next to the newest run for each part", () => {
    const rows = partRows([
      type("plate_digits", model({ task: "plate_digits", ocr }), model({ id: "n", task: "plate_digits", ocr: { ...ocr, by_group: { red: { images: 160, exact: 0.9 } } } })),
    ]);
    const red = rows.find((row) => row.part === "Red plates");
    expect(red).toMatchObject({ images: 160, chosen: "88%", candidate: "90%" });
    expect(rows.find((row) => row.part === "Green plates")).toMatchObject({ chosen: "33%", candidate: "—" });
    expect(rows.find((row) => row.part === "Newest passes the backend confirmed")).toMatchObject({ images: 60, chosen: "90%" });
  });

  it("shows finder scores by box without code names", () => {
    const metrics = { golden_version: "g", images: 283, map50: 0.9, map50_95: 0.7, per_class_map50_95: { plate: 0.71, truck_front: 0.8 } };
    const rows = partRows([type("truck_front", model({ task: "truck_front", metrics }), null)]);
    expect(rows.map((row) => row.part)).toEqual(["plate boxes", "front boxes"]);
    expect(rows[0]).toMatchObject({ chosen: "0.710", candidate: "—" });
  });

  it("skips the trial reader and models with no version", () => {
    expect(partRows([type("plate_ocr", model({ ocr }), null), type("plate", null, null)])).toEqual([]);
  });
});

describe("small helpers", () => {
  it("short names, golden set version and pictures scored", () => {
    expect(shortName("plate_digits")).toBe("Digits");
    expect(goldenVersionOf(model({ ocr }))).toBe("abcdef12");
    expect(goldenVersionOf(null)).toBeNull();
    expect(scoredOn(model({ ocr }))).toBe(193);
    expect(scoredOn(null)).toBeNull();
  });
});
