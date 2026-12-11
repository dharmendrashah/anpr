import { describe, expect, it } from "vitest";
import type { EditableBox } from "../components/BoxEditor";
import { pressRear } from "./rear";

const PLATE = 0;
const FRONT = 1;
const REAR = 2;

const box = (classId: number, over: Partial<EditableBox> = {}, x = 0.1): EditableBox => ({
  classId,
  rect: { x1: x, y1: 0.1, x2: x + 0.3, y2: 0.6 },
  origin: "human",
  confidence: null,
  ...over,
});

describe("pressRear", () => {
  it("changes the selected front to a rear or side at once and marks it converted", () => {
    const press = pressRear([box(FRONT)], 0, false);
    expect(press).toMatchObject({ kind: "changed", boxes: [{ classId: REAR, converted: true }] });
  });

  it("changes a converted box back, and the mark goes", () => {
    const press = pressRear([box(REAR, { converted: true })], 0, false);
    expect(press).toMatchObject({ kind: "changed", boxes: [{ classId: FRONT, converted: false }] });
  });

  it("does nothing on a selected plate box", () => {
    expect(pressRear([box(PLATE)], 0, false)).toEqual({ kind: "none" });
  });

  it("with nothing selected changes the only vehicle box when it is the AI's", () => {
    const press = pressRear([box(FRONT, { origin: "ai", confidence: 0.9 }), box(PLATE, {}, 0.5)], null, false);
    expect(press).toMatchObject({ kind: "changed", boxes: [{ classId: REAR }, { classId: PLATE }] });
  });

  it("with nothing selected asks for a second press when a person drew the vehicle box", () => {
    expect(pressRear([box(FRONT)], null, false).kind).toBe("pending");
    expect(pressRear([box(FRONT)], null, true).kind).toBe("changed");
  });

  it("with no vehicle box, or several, arms the next drag", () => {
    expect(pressRear([box(PLATE)], null, false).kind).toBe("armed");
    expect(pressRear([box(FRONT), box(REAR, {}, 0.6)], null, false).kind).toBe("armed");
  });

  it("refuses a change back to front when another front exists", () => {
    const boxes = [box(REAR, { converted: true }), box(FRONT, {}, 0.6)];
    expect(pressRear(boxes, 0, false)).toMatchObject({ kind: "refused" });
  });

  it("refuses to turn a rear back into a front when it sits on another rear", () => {
    const boxes = [box(REAR, { converted: true }), box(REAR)];
    expect(pressRear(boxes, 0, false)).toMatchObject({ kind: "refused" });
  });
});
