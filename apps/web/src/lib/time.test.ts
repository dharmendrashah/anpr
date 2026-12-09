import { describe, expect, it } from "vitest";
import { ago } from "./time";

const now = new Date("2026-12-09T12:00:00Z");
const before = (seconds: number) => new Date(now.getTime() - seconds * 1000).toISOString();

describe("ago", () => {
  it("says just now for the last few seconds", () => {
    expect(ago(before(10), now)).toBe("just now");
  });
  it("counts minutes, hours and days", () => {
    expect(ago(before(5 * 60), now)).toBe("5 min ago");
    expect(ago(before(3 * 3600), now)).toBe("3 h ago");
    expect(ago(before(86400), now)).toBe("1 day ago");
    expect(ago(before(3 * 86400), now)).toBe("3 days ago");
  });
  it("has words for no time and a broken time", () => {
    expect(ago(null, now)).toBe("never");
    expect(ago("not a date", now)).toBe("unknown");
  });
});
