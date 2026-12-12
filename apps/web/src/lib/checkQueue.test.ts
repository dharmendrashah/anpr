import { describe, expect, it } from "vitest";
import { checkItem } from "../test-utils";
import { admit, answered, dropped, EMPTY_QUEUE, isFrozen, leftCount, needsMore, restored, seen, skipped } from "./checkQueue";

const item = (id: string, over = {}) => checkItem({ id, image_id: `img-${id}`, ...over });
const three = [item("a"), item("b"), item("c")];
const withPicture = (one: ReturnType<typeof item>) => one.image_id !== null;

describe("the queue of pictures to answer", () => {
  it("shows the first picture and keeps the rest waiting", () => {
    const queue = admit(EMPTY_QUEUE, three, 3, withPicture);
    expect(queue.current?.id).toBe("a");
    expect(queue.waiting.map((one) => one.id)).toEqual(["b", "c"]);
  });

  it("does not show a frozen picture, and counts it", () => {
    const queue = admit(EMPTY_QUEUE, [item("a", { exam: true }), item("b", { golden: true }), item("c")], 3, withPicture);
    expect(queue.current?.id).toBe("c");
    expect(queue.frozen).toBe(2);
    expect(isFrozen(item("x", { exam: true }))).toBe(true);
  });

  it("drops a capture with no saved picture", () => {
    const queue = admit(EMPTY_QUEUE, [item("a", { image_id: null }), item("b")], 2, withPicture);
    expect(queue.current?.id).toBe("b");
    expect(queue.waiting).toEqual([]);
  });

  it("never adds the same picture twice, nor one already answered", () => {
    let queue = admit(EMPTY_QUEUE, three, 3, withPicture);
    queue = answered(queue);
    queue = admit(queue, three, 3, withPicture);
    expect(queue.current?.id).toBe("b");
    expect(queue.waiting.map((one) => one.id)).toEqual(["c"]);
    expect(queue.frozen).toBe(0);
  });

  it("does not count a frozen picture again when it is read again", () => {
    const frozen = [item("a", { exam: true })];
    const queue = admit(admit(EMPTY_QUEUE, frozen, 1, withPicture), frozen, 1, withPicture);
    expect(queue.frozen).toBe(1);
  });

  it("moves on after an answer, a skip and a drop, and counts the first two", () => {
    let queue = admit(EMPTY_QUEUE, [...three, item("d")], 4, withPicture);
    queue = answered(queue);
    queue = skipped(queue);
    queue = dropped(queue);
    expect(queue).toMatchObject({ answered: 1, skipped: 1, current: { id: "d" } });
    expect([...seen(queue)].sort()).toEqual(["a", "b", "c", "d"]);
  });

  it("ends with nothing current", () => {
    const queue = answered(admit(EMPTY_QUEUE, [item("a")], 1, withPicture));
    expect(queue.current).toBeNull();
    expect(answered(queue)).toBe(queue);
    expect(skipped(queue)).toBe(queue);
  });

  it("takes an answer back: that picture returns, the shown one waits", () => {
    let queue = admit(EMPTY_QUEUE, three, 3, withPicture);
    const first = queue.current!;
    queue = answered(queue);
    queue = restored(queue, first);
    expect(queue.current?.id).toBe("a");
    expect(queue.waiting.map((one) => one.id)).toEqual(["b", "c"]);
    expect(queue.answered).toBe(0);
    expect(queue.gone.has("a")).toBe(false);
    expect(queue.total).toBe(3);
  });

  it("works out about how many are left from the hub's count", () => {
    expect(leftCount(EMPTY_QUEUE)).toBeNull();
    let queue = admit(EMPTY_QUEUE, [item("a", { exam: true }), item("b"), item("c")], 10, withPicture);
    expect(leftCount(queue)).toBe(9);
    queue = answered(queue);
    expect(leftCount(queue)).toBe(8);
    queue = skipped(queue);
    expect(leftCount(queue)).toBe(7);
  });

  it("asks for more when fewer than three wait", () => {
    expect(needsMore(EMPTY_QUEUE)).toBe(true);
    expect(needsMore(admit(EMPTY_QUEUE, [item("a"), item("b"), item("c"), item("d")], 4, withPicture))).toBe(false);
  });
});
