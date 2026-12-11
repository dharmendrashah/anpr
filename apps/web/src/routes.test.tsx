import { describe, expect, it } from "vitest";
import { ROUTES, isActive, titleFor } from "./routes";

describe("route table", () => {
  it("gives every page a unique path", () => {
    const paths = ROUTES.map((r) => r.path);
    expect(new Set(paths).size).toBe(paths.length);
  });

  it("finds the title of a page, with or without path parameters", () => {
    expect(titleFor("/check")).toBe("Check");
    expect(titleFor("/captures")).toBe("Check");
    expect(titleFor("/captures/abc123")).toBe("Check");
    expect(titleFor("/captures/abc123/video")).toBe("Capture video");
    expect(titleFor("/gates/new")).toBe("Add a gate");
    expect(titleFor("/gates/gate-01")).toBe("Gate");
    expect(titleFor("/gates/gate-01/settings")).toBe("Gate");
    expect(titleFor("/releases/1.2.0")).toBe("Releases");
    expect(titleFor("/nowhere")).toBe("Not found");
  });

  it("marks a sidebar item active on its own page and on pages below it", () => {
    expect(isActive("/gates", "/gates")).toBe(true);
    expect(isActive("/gates", "/gates/gate-01/captures")).toBe(true);
    expect(isActive("/gates", "/gatesway")).toBe(false);
    expect(isActive("/check", "/gates")).toBe(false);
  });

  it("lights Check on the pages that sit under the old captures address", () => {
    expect(isActive("/check", "/check")).toBe(true);
    expect(isActive("/check", "/captures/analytics")).toBe(true);
    expect(isActive("/check", "/captures/evt-1/video")).toBe(true);
    expect(isActive("/gates", "/captures/analytics")).toBe(false);
    expect(isActive("/check", "/capturesque")).toBe(false);
  });

  it("puts every sidebar item on a page that exists", () => {
    for (const route of ROUTES.filter((r) => r.nav)) {
      expect(titleFor(route.nav?.to ?? "")).toBe(route.title);
    }
  });
});
