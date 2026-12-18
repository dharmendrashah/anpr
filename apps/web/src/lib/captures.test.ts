import { describe, expect, it } from "vitest";
import { CAPTURE_DEFAULTS, backendShort, handoverShort, parseCaptureQuery, plateOf, reasonText, toEventQuery } from "./captures";

const base = { ...CAPTURE_DEFAULTS };
const request = (changes: Partial<typeof base> = {}, fixedDevice?: string) => toEventQuery(parseCaptureQuery({ ...base, ...changes }), fixedDevice);

describe("capture filters", () => {
  it("turn the page's filters into the hub's request and drop the empty ones", () => {
    expect(request()).toEqual({ view: "needs-look", hours: 168, sort: "newest" });
  });

  it("calls the page's gate filter the hub's device filter, and a gate page's own gate wins", () => {
    expect(request({ gate: "gate-01" }).device).toBe("gate-01");
    expect(request({ gate: "gate-01" }, "gate-02").device).toBe("gate-02");
  });

  it("trims the search and passes the other filters through", () => {
    expect(request({ q: " 18 71 ", camera: "cam-1", decision: "held", backend: "not_found" })).toMatchObject({
      q: "18 71", camera: "cam-1", decision: "held", backend: "not_found",
    });
    expect(request({ q: "   " })).not.toHaveProperty("q");
  });

  it("sends dates instead of hours, and the new backend, result, version and release values", () => {
    expect(request({ from: "2026-12-04", to: "2026-12-05", hours: "6" })).toEqual({ view: "needs-look", from: "2026-12-04", to: "2026-12-05", sort: "newest" });
    expect(request({ from: "2026-12-04" })).toMatchObject({ from: "2026-12-04" });
    expect(request({ from: "2026-12-04" })).not.toHaveProperty("to");
    expect(request({ backend: "unasked", decision: "not_read", version: "none", release: "1.3.0" })).toMatchObject({ backend: "unasked", decision: "not_read", version: "none", release: "1.3.0" });
  });

  it("turns anything the hub would refuse in a pasted link into the default", () => {
    const sent = request({ from: "yesterday", to: "2026-12-05", version: "two", backend: "maybe", decision: "x", view: "x", hours: "5" });
    expect(sent).toEqual({ view: "needs-look", hours: 168, sort: "newest" });
    expect(request({ to: "2026-12-05" })).not.toHaveProperty("to"); // a to without a from
  });
});

describe("words", () => {
  it("gives each reason a plain name and passes an unknown one through", () => {
    expect(reasonText("backend_not_found")).toBe("Backend found no vehicle");
    expect(reasonText("backend_partial")).toBe("Backend matched only part");
    expect(reasonText("backend_failed")).toBe("Backend did not answer");
    expect(reasonText("something_new")).toBe("something_new");
  });

  it("joins the digits and letters of a read, or says there is none", () => {
    expect(plateOf({ digits: "1871", letters: "WA" })).toBe("1871WA");
    expect(plateOf({ digits: "1871", letters: null })).toBe("1871");
    expect(plateOf({ digits: null, letters: null })).toBeNull();
  });

  it("describes the backend answer in a few words", () => {
    const v = (status: "verified" | "not_found" | "skipped" | "rejected" | "error", match: string | null = null) => ({ status, queried: "1", match_type: match, matched_value: null, next_action: null, http_status: null, message: null });
    expect(backendShort(null)).toBe("Not reported");
    expect(backendShort(v("verified", "FULL_VEHICLE_NUMBER"))).toBe("Vehicle found");
    expect(backendShort(v("verified", "FIRST_3_DIGITS"))).toBe("Found (first 3 digits)");
    expect(backendShort(v("not_found"))).toBe("No vehicle found");
    expect(backendShort(v("skipped"))).toBe("Not asked");
    expect(backendShort(v("error"))).toBe("No answer");
    expect(backendShort(v("rejected"))).toBe("Request refused");
  });
});

describe("handoverShort", () => {
  it("says what the controller did, with the reason when there is one", () => {
    expect(handoverShort(null)).toBe("–");
    expect(handoverShort({ outcome: "sent", note: "" })).toBe("Sent");
    expect(handoverShort({ outcome: "refused", note: "HTTP 409 for 47 s, then the vehicle left" })).toBe("Refused: HTTP 409 for 47 s, then the vehicle left");
    expect(handoverShort({ outcome: "not_sent", note: "backend did not find the plate" })).toBe("Not sent: backend did not find the plate");
    expect(handoverShort({ outcome: "not_sent", note: "" })).toBe("Not sent");
  });
});
