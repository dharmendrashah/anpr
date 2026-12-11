import { describe, expect, it } from "vitest";
import {
  ANALYTICS_DEFAULTS,
  addDays,
  analyticsLink,
  bucketAxis,
  bucketLabel,
  captureLink,
  confirmedLine,
  daysBetween,
  filterCount,
  groupSlice,
  omanDay,
  parseAnalytics,
  parseSort,
  rateOf,
  rateText,
  toAnalyticsQuery,
} from "./analytics";
import { counts } from "../test-utils";

const base = { ...ANALYTICS_DEFAULTS };
const parsed = (changes: Partial<typeof base> = {}) => parseAnalytics({ ...base, ...changes });

describe("analytics filters", () => {
  it("ask the hub for seven days and nothing else by default", () => {
    expect(toAnalyticsQuery(parsed())).toEqual({ range: "7d" });
  });

  it("send dates instead of the range, and the filters that are set", () => {
    expect(toAnalyticsQuery(parsed({ range: "30d", from: "2026-12-01", to: "2026-12-03", gate: "g1", camera: "c1", backend: "unasked", version: "none", release: "1.3.0", twins: "show" }))).toEqual({
      from: "2026-12-01", to: "2026-12-03", gate: "g1", camera: "c1", backend: "unasked", version: "none", release: "1.3.0", twins: "show",
    });
  });

  it("turn anything the hub would refuse in a pasted link into the default", () => {
    const sent = toAnalyticsQuery(parsed({ range: "year", split: "colour", from: "yesterday", to: "2026-12-05", backend: "problem", version: "two", twins: "hide" }));
    expect(sent).toEqual({ range: "7d" });
    expect(toAnalyticsQuery(parsed({ to: "2026-12-05" }))).toEqual({ range: "7d" });
  });

  it("ask for all time and for a split, and keep a known split from the address", () => {
    expect(toAnalyticsQuery(parsed({ range: "all", split: "version" }))).toEqual({ range: "all", split: "version" });
    expect(toAnalyticsQuery(parsed({ split: "gate" }))).toEqual({ range: "7d", split: "gate" });
  });

  it("count the filters that are set, not the dates", () => {
    expect(filterCount(parsed({ from: "2026-12-01", range: "30d" }))).toBe(0);
    expect(filterCount(parsed({ gate: "g1", backend: "found", twins: "show" }))).toBe(3);
  });

  it("read the table sort from the address", () => {
    expect(parseSort("")).toEqual({ key: "day", ascending: false });
    expect(parseSort("read-asc")).toEqual({ key: "read", ascending: true });
    expect(parseSort("nonsense")).toEqual({ key: "day", ascending: false });
  });
});

describe("analytics days", () => {
  it("use Oman time, four hours ahead of UTC", () => {
    expect(omanDay("2026-12-04T19:59:59Z")).toBe("2026-12-04");
    expect(omanDay("2026-12-04T20:00:00Z")).toBe("2026-12-05");
  });

  it("add and count days across a month end", () => {
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addDays("2026-12-05", -90)).toBe("2026-09-06");
    expect(daysBetween("2026-09-06", "2026-12-05")).toBe(90);
  });
});

describe("analytics numbers", () => {
  it("say how many reads were confirmed, with a rate only from twenty reads", () => {
    const few = counts({ confirmed: 9, not_found: 1 });
    expect(confirmedLine(few)).toBe("9 of 10 read were confirmed");
    expect(rateOf(few)).toBeNull();
    expect(rateText(few)).toBe("too few reads");
    const enough = counts({ confirmed: 15, not_found: 5 });
    expect(rateOf(enough)).toBe(75);
    expect(rateText(enough)).toBe("75%");
    expect(confirmedLine(counts({ confirmed: 1 }))).toBe("1 of 1 read was confirmed");
    expect(confirmedLine(counts({ held: 3 }))).toBe("No plates read");
  });
});

describe("links to the capture list", () => {
  const link = (changes: Partial<typeof base> = {}, slice = {}) => captureLink(parsed(changes), { from: "2026-12-04", to: "2026-12-04", ...slice });

  it("show every capture of the day, with the first camera only, like the chart", () => {
    expect(link()).toBe("/check?side=gate&view=all&from=2026-12-04&to=2026-12-04&twins=hide");
  });

  it("carry the filters and drop the twin rule when twins are included", () => {
    expect(link({ gate: "g1", camera: "c1", version: "2", release: "1.3.0", twins: "show" })).toBe(
      "/check?side=gate&view=all&from=2026-12-04&to=2026-12-04&gate=g1&camera=c1&version=2&release=1.3.0",
    );
  });

  it("ask for read plates whenever a backend answer is asked for", () => {
    expect(link({}, { backend: "found" })).toContain("backend=found&decision=read");
    expect(link({ backend: "error" })).toContain("backend=error&decision=read");
    expect(link({}, { decision: "not_read" })).toContain("decision=not_read");
    expect(link({}, { decision: "read" })).toContain("decision=read");
  });

  it("link from the list to the analytics page with the filters they share", () => {
    expect(analyticsLink({ gate: "g1", camera: "", version: "", release: "", from: "", to: "" })).toBe("/captures/analytics?gate=g1");
    expect(analyticsLink({ gate: "", camera: "", version: "", release: "", from: "", to: "" })).toBe("/captures/analytics");
  });
});

describe("names of bars", () => {
  it("name a day, a week and a month in words, and by their first day under the bar", () => {
    expect(bucketLabel({ start: "2026-12-04", end: "2026-12-04" }, "day")).toBe("Fri, 4 Dec 2026");
    expect(bucketLabel({ start: "2026-11-30", end: "2026-12-06" }, "week")).toBe("30 Nov to 6 Dec");
    expect(bucketLabel({ start: "2026-11-01", end: "2026-11-30" }, "month")).toBe("November 2026");
    expect(bucketAxis({ start: "2026-11-30" }, "week")).toBe("30 Nov");
    expect(bucketAxis({ start: "2026-11-01" }, "month")).toBe("Nov 26");
  });

  it("say the days when a week or month is cut short by the range", () => {
    expect(bucketLabel({ start: "2026-12-01", end: "2026-12-05" }, "month")).toBe("1 Dec to 5 Dec");
    expect(bucketLabel({ start: "2026-10-03", end: "2026-10-04" }, "week")).toBe("3 Oct to 4 Oct");
    expect(bucketLabel({ start: "2026-12-05", end: "2026-12-05" }, "week")).toBe("Sat, 5 Dec 2026");
  });
});

describe("groups", () => {
  it("open the captures of the group over the range, with only the filters the hub names", () => {
    const base = { gate: "", camera: "", backend: "", version: "", release: "", twins: "", split: "", range: "7d", from: "", to: "", sort: "day" };
    const group = { filter: { gate: "g1", camera: "c1", version: "2" } };
    expect(captureLink(base, groupSlice(group, "2026-12-01", "2026-12-05"))).toBe("/check?side=gate&view=all&from=2026-12-01&to=2026-12-05&gate=g1&camera=c1&version=2&twins=hide");
    expect(captureLink(base, groupSlice({ filter: { release: "none" } }, "2026-12-01", "2026-12-05"))).toContain("release=none");
  });
});
