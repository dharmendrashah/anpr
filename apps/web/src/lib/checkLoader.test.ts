import { describe, expect, it, vi } from "vitest";
import { checkItem } from "../test-utils";
import { loadBatch, PAGE, type CheckSource } from "./checkLoader";

const usable = (one: ReturnType<typeof item>) => one.image_id !== null;
const QUERY = { source: "gate", near: "unanswered", hours: 720 } as const;
const item = (id: string, over = {}) => checkItem({ id, image_id: `img-${id}`, ...over });
const page = (n: number, from: number, over = {}) => Array.from({ length: n }, (_, i) => item(`i${from + i}`, over));

function source(pages: ReturnType<typeof item>[][], total: number): CheckSource & { check: ReturnType<typeof vi.fn> } {
  return { check: vi.fn(async (query) => ({ total, items: pages[(query.offset ?? 0) / PAGE] ?? [] })) };
}

describe("reading the queue from the hub", () => {
  it("asks for the fronts with no close-or-far answer, from the start", async () => {
    const hub = source([page(2, 0)], 2);
    const batch = await loadBatch(hub, QUERY, new Set(), usable);
    expect(hub.check).toHaveBeenCalledWith({ ...QUERY, limit: PAGE, offset: 0 });
    expect(batch.items).toHaveLength(2);
    expect(batch.total).toBe(2);
  });

  it("moves to the next page when the whole page was seen already", async () => {
    const first = page(PAGE, 0);
    const hub = source([first, page(3, PAGE)], PAGE + 3);
    const batch = await loadBatch(hub, QUERY, new Set(first.map((one) => one.id)), usable);
    expect(hub.check).toHaveBeenCalledTimes(2);
    expect(batch.items).toHaveLength(PAGE + 3);
  });

  it("moves on past a page of frozen pictures, and returns them so they are counted", async () => {
    const hub = source([page(PAGE, 0, { exam: true }), page(1, PAGE)], PAGE + 1);
    const batch = await loadBatch(hub, QUERY, new Set(), usable);
    expect(hub.check).toHaveBeenCalledTimes(2);
    expect(batch.items.filter((one) => one.exam)).toHaveLength(PAGE);
  });

  it("stops at the last page, even when nothing there is useful", async () => {
    const hub = source([page(2, 0, { image_id: null })], 2);
    const batch = await loadBatch(hub, QUERY, new Set(), usable);
    expect(hub.check).toHaveBeenCalledTimes(1);
    expect(batch.items).toHaveLength(2);
  });

  it("stops on an empty page", async () => {
    const hub = source([[]], 500);
    expect((await loadBatch(hub, QUERY, new Set(), usable)).items).toEqual([]);
  });

  it("lets a failure through", async () => {
    await expect(loadBatch({ check: vi.fn(async () => Promise.reject(new Error("down"))) }, QUERY, new Set(), usable)).rejects.toThrow("down");
  });
});
