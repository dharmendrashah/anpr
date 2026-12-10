import { describe, expect, it } from "vitest";
import { TtlCache, stableLink, clearCaches } from "./cache";

describe("caches", () => {
  it("keeps a value until it is too old", () => {
    let now = 0;
    const cache = new TtlCache<number>(1000, () => now);
    cache.set("a", 1);
    now = 999;
    expect(cache.get("a")).toBe(1);
    now = 1001;
    expect(cache.get("a")).toBeUndefined();
  });

  it("keeps the first picture link of a capture, so the browser reuses the download", () => {
    clearCaches();
    expect(stableLink("evt-1", "https://x/a?sig=1")).toBe("https://x/a?sig=1");
    expect(stableLink("evt-1", "https://x/a?sig=2")).toBe("https://x/a?sig=1");
    expect(stableLink("evt-2", null)).toBeNull();
  });
});
