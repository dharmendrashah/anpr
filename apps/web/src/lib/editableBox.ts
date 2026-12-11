import type { Rect } from "./geometry";

export interface EditableBox {
  classId: number;
  rect: Rect;
  origin: "ai" | "human";
  /** How sure the AI was. Null for boxes a person drew. */
  confidence: number | null;
  /** The `r` key has just changed this box between front and rear or side, and nothing else since. */
  converted?: boolean;
}
