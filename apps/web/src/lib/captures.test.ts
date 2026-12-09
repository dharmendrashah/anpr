import { describe, expect, it } from "vitest";
import { CAPTURE_DEFAULTS, backendShort, plateOf, reasonText, toEventQuery } from "./captures";

const base = { ...CAPTURE_DEFAULTS };

describe("capture filters", () => {
  it("turn the page's filters into the hub's request and drop the empty ones", () => {
    expect(toEventQuery(base)).toEqual({ view: "needs-look", hours: 168, sort: "newest" });
  });

  it("calls the page's gate filter the hub's device filter, and a gate page's own gate wins", () => {
    expect(toEventQuery({ ...base, gate: "gate-01" }).device).toBe("gate-01");
    expect(toEventQuery({ ...base, gate: "gate-01" }, "gate-02").device).toBe("gate-02");
  });

  it("trims the search and passes the other filters through", () => {
    expect(toEventQuery({ ...base, q: " 18 71 ", camera: "cam-1", decision: "held", backend: "not_found" })).toMatchObject({
      q: "18 71", camera: "cam-1", decision: "held", backend: "not_found",
    });
    expect(toEventQuery({ ...base, q: "   " })).not.toHaveProperty("q");
  });
});

describe("words", () => {
  it("gives each reason a plain name and passes an unknown one through", () => {
    expect(reasonText("backend_not_found")).toBe("Backend found no vehicle");
    expect(reasonText("something_new")).toBe("something_new");
  });

  it("joins the digits and letters of a read, or says there is none", () => {
    expect(plateOf({ digits: "1871", letters: "WA" })).toBe("1871WA");
    expect(plateOf({ digits: "1871", letters: null })).toBe("1871");
    expect(plateOf({ digits: null, letters: null })).toBeNull();
  });

  it("describes the backend answer in a few words", () => {
    const v = (status: "verified" | "not_found" | "skipped" | "error", match: string | null = null) => ({ status, queried: "1", match_type: match, matched_value: null, next_action: null, http_status: null, message: null });
    expect(backendShort(null)).toBe("Not reported");
    expect(backendShort(v("verified", "FULL_VEHICLE_NUMBER"))).toBe("Vehicle found");
    expect(backendShort(v("verified", "FIRST_3_DIGITS"))).toBe("Found (first 3 digits)");
    expect(backendShort(v("not_found"))).toBe("No vehicle found");
    expect(backendShort(v("skipped"))).toBe("Not asked");
    expect(backendShort(v("error"))).toBe("No answer");
  });
});
