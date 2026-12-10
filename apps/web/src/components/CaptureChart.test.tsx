import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { describe, expect, it } from "vitest";
import { CaptureChart, niceMax, type Bar } from "./CaptureChart";
import { counts } from "../test-utils";

function Where() {
  const { pathname, search } = useLocation();
  return <div data-testid="where">{pathname + search}</div>;
}

const bars: Bar[] = [
  { day: "2026-12-03", partial: false, counts: counts(), href: "/captures?d=3" },
  { day: "2026-12-04", partial: false, counts: counts({ confirmed: 6, not_found: 2, held: 1 }), href: "/captures?d=4" },
  { day: "2026-12-05", partial: true, counts: counts({ confirmed: 3, rejected: 1, error: 1, unasked: 1 }), href: "/captures?d=5" },
];

const show = () =>
  render(
    <MemoryRouter>
      <Where />
      <CaptureChart bars={bars} />
    </MemoryRouter>,
  );

describe("axis", () => {
  it("ends on a round number", () => {
    expect([0, 3, 4, 5, 11, 37, 120, 999].map(niceMax)).toEqual([4, 4, 4, 5, 20, 50, 200, 1000]);
  });
});

describe("capture chart", () => {
  it("draws one slot per day and says that today is not over", () => {
    show();
    expect(screen.getAllByTestId(/^bar-/)).toHaveLength(3);
    expect(screen.getByText("so far")).toBeInTheDocument();
  });

  it("shows only the parts that have captures, in order from the bottom, and the unread part as an outline", () => {
    show();
    const parts = screen.getByTestId("bar-2026-12-04").querySelectorAll("rect[stroke]");
    // the transparent hit area has no stroke; then confirmed, not known, and the dashed unread outline
    expect([...parts].map((p) => p.getAttribute("stroke"))).toEqual(["var(--cap-confirmed)", "var(--cap-unknown)", "var(--cap-unread)"]);
    expect(parts[2]?.getAttribute("fill")).toBe("none");
  });

  it("gives neighbouring parts different patterns, not only different colours", () => {
    show();
    const fills = [...screen.getByTestId("bar-2026-12-05").querySelectorAll("rect[stroke]")].map((p) => p.getAttribute("fill"));
    expect(new Set(fills).size).toBe(fills.length);
    expect(fills).toContain("url(#cap-pattern-dots)");
    expect(fills).toContain("url(#cap-pattern-cross)");
  });

  it("reads the newest day out first, and a bar to open its captures", async () => {
    show();
    expect(screen.getByTestId("chart-readout")).toHaveTextContent("Sat, 5 Dec 2026 so far: 6 seen, 6 read, 3 of 6 read were confirmed.");
    await userEvent.click(screen.getByTestId("bar-2026-12-04"));
    expect(screen.getByTestId("where")).toHaveTextContent("/captures?d=4");
  });

  it("is one tab stop: arrows move between days and Enter opens the captures", async () => {
    show();
    await userEvent.tab();
    expect(screen.getByRole("group", { name: /Vehicles per day/ })).toHaveFocus();
    await userEvent.keyboard("{ArrowLeft}");
    expect(screen.getByTestId("chart-readout")).toHaveTextContent("Fri, 4 Dec 2026: 9 seen, 8 read, 6 of 8 read were confirmed.");
    await userEvent.keyboard("{Home}");
    expect(screen.getByTestId("chart-readout")).toHaveTextContent("Thu, 3 Dec 2026: 0 seen");
    await userEvent.keyboard("{ArrowLeft}");
    expect(screen.getByTestId("chart-readout")).toHaveTextContent("Thu, 3 Dec 2026");
    await userEvent.keyboard("{End}{Enter}");
    expect(screen.getByTestId("where")).toHaveTextContent("/captures?d=5");
  });

  it("has a real link in the readout for anyone who does not use arrows", () => {
    show();
    expect(screen.getByRole("link", { name: "Open these captures" })).toHaveAttribute("href", "/captures?d=5");
  });
});
