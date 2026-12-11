import { HUB_CLASSES } from "../api/classes.gen";
import type { EditableBox } from "../components/BoxEditor";
import { REAR_ON_FRONT_MESSAGE, rearOnFront } from "./review";

const PLATE = HUB_CLASSES.indexOf("plate");
const TRUCK_FRONT = HUB_CLASSES.indexOf("truck_front");
const REAR_SIDE = HUB_CLASSES.indexOf("rear_side");

/** What one press of `r` does. The editor applies it; nothing here touches the screen. */
export type RearPress =
  | { kind: "none" }
  | { kind: "changed"; boxes: EditableBox[]; note: string }
  | { kind: "pending"; note: string }
  | { kind: "armed"; note: string }
  | { kind: "refused"; note: string };

const isVehicle = (box: EditableBox): boolean => box.classId === TRUCK_FRONT || box.classId === REAR_SIDE;

function convert(boxes: readonly EditableBox[], index: number): RearPress {
  const box = boxes[index];
  if (box === undefined) return { kind: "none" };
  const toRear = box.classId === TRUCK_FRONT;
  if (!toRear && boxes.some((other, i) => i !== index && other.classId === TRUCK_FRONT)) {
    return { kind: "refused", note: "One front per image. Delete the other front first." };
  }
  const undo = box.converted === true;
  const next = boxes.map((one, i) =>
    i === index ? { ...one, classId: toRear ? REAR_SIDE : TRUCK_FRONT, converted: !undo } : one,
  );
  if (rearOnFront(next)) return { kind: "refused", note: REAR_ON_FRONT_MESSAGE };
  const name = toRear ? "rear or side" : "front";
  return { kind: "changed", boxes: next, note: undo ? `Changed back to ${name}.` : `Changed to ${name}. Press r to undo.` };
}

/**
 * `r` on the selected vehicle box changes it at once. With nothing selected it changes the only
 * vehicle box: at once when it is the AI's or was just changed, after a second press when a person
 * drew it. With none or several it arms the next drag as a rear or side. A plate box does nothing.
 */
export function pressRear(boxes: readonly EditableBox[], selected: number | null, pending: boolean): RearPress {
  const chosen = selected === null ? undefined : boxes[selected];
  if (selected !== null && chosen !== undefined) {
    return chosen.classId === PLATE ? { kind: "none" } : convert(boxes, selected);
  }
  const vehicles = boxes.flatMap((box, index) => (isVehicle(box) ? [index] : []));
  const only = vehicles.length === 1 ? vehicles[0] : undefined;
  const box = only === undefined ? undefined : boxes[only];
  if (only === undefined || box === undefined) {
    return { kind: "armed", note: "Drawing rear/side: drag on the photo to mark it. Esc stops." };
  }
  if (box.origin === "ai" || box.converted === true || pending) return convert(boxes, only);
  const to = box.classId === TRUCK_FRONT ? "rear or side" : "front";
  return { kind: "pending", note: `Press r again to change it to ${to}.` };
}
