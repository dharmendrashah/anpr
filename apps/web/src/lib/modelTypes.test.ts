import { describe, expect, it } from "vitest";
import { MODEL_TYPES, isTrial, modelLabel, modelVersionName } from "./modelTypes";

describe("model names", () => {
  it("lists the four models in the order a vehicle goes through them", () => {
    expect(MODEL_TYPES.map((type) => type.task)).toEqual(["truck_front", "plate", "plate_digits", "plate_ocr"]);
  });

  it("gives each model its own label", () => {
    expect(new Set(MODEL_TYPES.map((type) => type.label)).size).toBe(4);
    expect(modelLabel("plate_digits")).toBe("Digit reader");
  });

  it("says a version as the name and a number", () => {
    expect(modelVersionName("plate", 6)).toBe("Plate finder v6");
  });

  it("only calls the digit and letter reader a trial", () => {
    expect(MODEL_TYPES.filter((type) => isTrial(type.task)).map((type) => type.task)).toEqual(["plate_ocr"]);
  });

  it("falls back to a spaced code name for an unknown model", () => {
    expect(modelLabel("rear_side")).toBe("rear side");
  });
});
