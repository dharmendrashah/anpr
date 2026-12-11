import { describe, expect, it } from "vitest";
import { checkLink, parseSide } from "./check";

describe("check links", () => {
  it("takes a missing or unknown side to be the gate", () => {
    expect(parseSide(null)).toBe("gate");
    expect(parseSide("nonsense")).toBe("gate");
    expect(parseSide("pictures")).toBe("pictures");
  });

  it("always writes the side, then the other values, and drops empty ones", () => {
    expect(checkLink("gate")).toBe("/check?side=gate");
    expect(checkLink("pictures", { queue: "needs_plate", device: "" })).toBe("/check?side=pictures&queue=needs_plate");
  });
});
