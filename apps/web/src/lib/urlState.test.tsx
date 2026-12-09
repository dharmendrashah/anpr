import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, useLocation } from "react-router";
import { describe, expect, it } from "vitest";
import { oneOf, toQueryString, useQueryState, wholeNumber } from "./urlState";

const DEFAULTS = { view: "needs-look", q: "", page: "0" };

function setup(url = "/captures") {
  const wrapper = ({ children }: { children: ReactNode }) => <MemoryRouter initialEntries={[url]}>{children}</MemoryRouter>;
  return renderHook(
    () => {
      const state = useQueryState(DEFAULTS, { resetsPage: "page" });
      return { state, location: useLocation() };
    },
    { wrapper },
  );
}

describe("useQueryState", () => {
  it("gives the defaults when the address has no query", () => {
    expect(setup().result.current.state[0]).toEqual(DEFAULTS);
  });

  it("reads the values from the address", () => {
    expect(setup("/captures?view=all&q=1871&page=2").result.current.state[0]).toEqual({ view: "all", q: "1871", page: "2" });
  });

  it("writes a changed value to the address and leaves a default out of it", () => {
    const { result } = setup();
    act(() => result.current.state[1]({ view: "all" }));
    expect(result.current.location.search).toBe("?view=all");
    act(() => result.current.state[1]({ view: "needs-look" }));
    expect(result.current.location.search).toBe("");
  });

  it("keeps the other filters when one changes", () => {
    const { result } = setup("/captures?view=all&q=18");
    act(() => result.current.state[1]({ q: "1871" }));
    expect(new URLSearchParams(result.current.location.search).get("view")).toBe("all");
    expect(new URLSearchParams(result.current.location.search).get("q")).toBe("1871");
  });

  it("goes back to the first page when a filter changes, but not when the page itself does", () => {
    const { result } = setup("/captures?page=3");
    act(() => result.current.state[1]({ view: "all" }));
    expect(result.current.location.search).toBe("?view=all");
    act(() => result.current.state[1]({ page: "2" }));
    expect(new URLSearchParams(result.current.location.search).get("page")).toBe("2");
  });

  it("can replace the history entry, as typing in a search box should", () => {
    const { result } = setup();
    act(() => result.current.state[1]({ q: "1" }, { replace: true }));
    act(() => result.current.state[1]({ q: "18" }, { replace: true }));
    expect(result.current.location.search).toBe("?q=18");
  });

  it("clears a value given as empty", () => {
    const { result } = setup("/captures?q=1871");
    act(() => result.current.state[1]({ q: "" }));
    expect(result.current.location.search).toBe("");
  });
});

describe("helpers for values from a pasted link", () => {
  it("accepts only the allowed values", () => {
    expect(oneOf("held", ["read", "held"] as const, "read")).toBe("held");
    expect(oneOf("<script>", ["read", "held"] as const, "read")).toBe("read");
  });
  it("accepts only whole numbers from the minimum up", () => {
    expect(wholeNumber("3", 0)).toBe(3);
    expect(wholeNumber("-1", 0)).toBe(0);
    expect(wholeNumber("2.5", 0)).toBe(0);
    expect(wholeNumber("abc", 7)).toBe(7);
    expect(wholeNumber("0", 5, 1)).toBe(5);
  });
  it("builds a query string for a link, leaving out defaults and blanks", () => {
    expect(toQueryString({ view: "all", q: "", page: "0" }, DEFAULTS)).toBe("?view=all");
    expect(toQueryString({ view: "needs-look", q: "", page: "0" }, DEFAULTS)).toBe("");
    expect(toQueryString({ q: "a b&c" })).toBe("?q=a%20b%26c");
  });
});
