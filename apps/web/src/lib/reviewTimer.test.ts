import { beforeEach, describe, expect, it } from "vitest";
import { IDLE_MS, ReviewTimer, summarise, type Store } from "./reviewTimer";

function memoryStore(): Store & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => void data.set(key, value),
    removeItem: (key) => void data.delete(key),
  };
}

describe("summarise", () => {
  it("is null with fewer than five values", () => {
    expect(summarise([1, 2, 3, 4])).toBeNull();
  });

  it("gives the median and quartiles of unsorted values", () => {
    const result = summarise([9, 1, 5, 3, 7]);
    expect(result).toEqual({ count: 5, median: 5, lower: 3, upper: 7 });
  });

  it("works a line between neighbours for an even count", () => {
    const result = summarise([1, 2, 3, 4, 5, 6]);
    expect(result?.median).toBe(3.5);
    expect(result?.lower).toBe(2.25);
    expect(result?.upper).toBe(4.75);
  });
});

describe("ReviewTimer", () => {
  let now: number;
  let store: ReturnType<typeof memoryStore>;
  let timer: ReviewTimer;

  beforeEach(() => {
    now = 0;
    store = memoryStore();
    timer = new ReviewTimer(() => now, store);
  });

  /** Load image `id`, wait `ms`, save it. */
  const handle = (id: string, ms: number, queue = "needs_plate") => {
    timer.imageLoaded(id, queue);
    now += ms;
    timer.commit(queue, timer.stop(id), 390);
  };

  it("a store that refuses to write does not break a save", () => {
    store.setItem = () => {
      throw new Error("quota");
    };
    expect(() => handle("a", 4000)).not.toThrow();
  });

  it("counts the time from the picture load to the save action", () => {
    for (const [i, ms] of [4000, 6000, 8000, 10000, 12000].entries()) handle(`i${i}`, ms);
    const stats = timer.stats("needs_plate");
    expect(stats.count).toBe(5);
    expect(stats.typing?.median).toBe(8000);
  });

  it("says too few under five images", () => {
    handle("a", 3000);
    expect(timer.stats("needs_plate").typing).toBeNull();
    expect(timer.stats("needs_plate").count).toBe(1);
  });

  it("keeps each queue apart and tags the sample with the layout and the screen width", () => {
    handle("a", 3000, "proposed");
    expect(timer.stats("needs_plate").count).toBe(0);
    expect(timer.samples("proposed")).toEqual([{ typing: 3000, layout: "full editor", width: 390 }]);
  });

  it("tags a plate-only sample, and counts the full-editor ones apart", () => {
    timer.imageLoaded("a", "needs_plate", "plate-only");
    now += 3000;
    timer.commit("needs_plate", timer.stop("a"), 1280);
    handle("b", 5000);
    expect(timer.samples("needs_plate").map((s) => s.layout)).toEqual(["plate-only", "full editor"]);
    expect(timer.stats("needs_plate").fullEditor).toBe(1);
  });

  it("opening the full editor after the load keeps the start time and changes the tag", () => {
    timer.imageLoaded("a", "needs_plate", "plate-only");
    now += 2000;
    timer.setLayout("a", "full editor");
    now += 3000;
    timer.commit("needs_plate", timer.stop("a"), 1280);
    expect(timer.samples("needs_plate")).toEqual([{ typing: 5000, layout: "full editor", width: 1280 }]);
  });

  it("opening the full editor before the plate picture loads still tags the sample full editor", () => {
    timer.setLayout("a", "full editor");
    timer.imageLoaded("a", "needs_plate", "plate-only");
    now += 4000;
    timer.commit("needs_plate", timer.stop("a"), 1280);
    expect(timer.samples("needs_plate")[0]?.layout).toBe("full editor");
    handle("b", 1000); // the next image is not affected
    expect(timer.samples("needs_plate")[1]?.layout).toBe("full editor");
    timer.imageLoaded("c", "needs_plate", "plate-only");
    timer.commit("needs_plate", timer.stop("c"), 1280);
    expect(timer.samples("needs_plate")[2]?.layout).toBe("plate-only");
  });

  it("leaves an idle image out of the samples and counts it apart", () => {
    handle("a", IDLE_MS + 1);
    expect(timer.stats("needs_plate")).toMatchObject({ count: 0, idle: 1 });
  });

  it("measures latency from the save to the next picture load", () => {
    for (let i = 0; i < 6; i += 1) {
      handle(`i${i}`, 1000);
      now += 100 * (i + 1);
    }
    // five waits sit between six images: 100, 200, 300, 400, 500
    expect(timer.stats("needs_plate").latency).toMatchObject({ count: 5, median: 300 });
  });

  it("books the latency under the queue the next picture belongs to", () => {
    handle("a", 1000, "proposed");
    now += 500;
    timer.imageLoaded("b", "proposed");
    const raw = JSON.parse(store.data.get("anpr-review-timer") ?? "{}") as Record<string, { latency: number[] }>;
    expect(raw.proposed?.latency).toEqual([500]);
  });

  it("does not count a skipped image or carry its time to the next one", () => {
    timer.imageLoaded("a", "needs_plate");
    now += 50_000;
    timer.abandon();
    expect(timer.stop("a")).toBeNull();
    timer.imageLoaded("b", "needs_plate");
    now += 2000;
    timer.commit("needs_plate", timer.stop("b"), null);
    expect(timer.samples("needs_plate").map((s) => s.typing)).toEqual([2000]);
  });

  it("does not count a Back then a re-save as a new sample", () => {
    handle("a", 3000);
    timer.abandon(); // Back
    handle("a", 1000);
    expect(timer.stats("needs_plate").count).toBe(1);
  });

  it("counts nothing when the save fails", () => {
    timer.imageLoaded("a", "needs_plate");
    now += 3000;
    timer.stop("a"); // the action happened, the save did not work out
    expect(timer.stats("needs_plate").count).toBe(0);
  });

  it("ignores a stop for an image whose picture never loaded", () => {
    expect(timer.stop("a")).toBeNull();
    timer.commit("needs_plate", null, null);
    expect(timer.stats("needs_plate").count).toBe(0);
  });

  it("ignores a second load event for the same image", () => {
    timer.imageLoaded("a", "needs_plate");
    now += 4000;
    timer.imageLoaded("a", "needs_plate");
    now += 1000;
    timer.commit("needs_plate", timer.stop("a"), null);
    expect(timer.samples("needs_plate")[0]?.typing).toBe(5000);
  });

  it("keeps only the newest 200 samples", () => {
    for (let i = 0; i < 205; i += 1) handle(`i${i}`, i + 1);
    const samples = timer.samples("needs_plate");
    expect(samples).toHaveLength(200);
    expect(samples[0]?.typing).toBe(6);
  });

  it("resets one queue", () => {
    handle("a", 1000, "proposed");
    handle("b", 1000, "needs_plate");
    timer.reset("proposed");
    expect(timer.stats("proposed").count).toBe(0);
    expect(timer.stats("needs_plate").count).toBe(1);
  });

  it("survives a damaged stored value", () => {
    store.setItem("anpr-review-timer", "{not json");
    expect(timer.stats("needs_plate").count).toBe(0);
    store.setItem("anpr-review-timer", JSON.stringify({ needs_plate: { samples: "x" } }));
    expect(timer.stats("needs_plate").count).toBe(0);
  });

  it("is read again by a new timer on the same store", () => {
    handle("a", 2500);
    const again = new ReviewTimer(() => now, store);
    expect(again.samples("needs_plate")).toHaveLength(1);
  });
});
