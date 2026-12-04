import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { Stats } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { Overview } from "./Overview";

const stats = (over: Partial<Stats["images"]> = {}): Stats => ({
  images: { total: 2643, by_status: { auto_accepted: 1645, proposed: 998 }, golden: 0, audit_pending: 159, ...over },
  champions: { plate: { id: "plate-1", map50_95: null }, truck_front: null },
  jobs: [],
});

const show = (value: Stats, onGo?: () => void) => {
  const api = { stats: vi.fn(async () => value) } as unknown as Api;
  render(
    <ApiContext.Provider value={api}>
      <Overview onGoToReview={onGo} />
    </ApiContext.Provider>,
  );
};

describe("Overview", () => {
  it("explains the numbers in plain words and warns that there is no golden set", async () => {
    show(stats());
    expect(await screen.findByText("No golden set yet")).toBeInTheDocument();
    expect(screen.getByText("Review the 998 images the AI was unsure about")).toBeInTheDocument();
    expect(screen.getByText("1,645")).toBeInTheDocument();
    expect(screen.getByText("not measured")).toBeInTheDocument();
  });

  it("drops the warning once a golden set exists", async () => {
    show(stats({ golden: 200 }));
    await screen.findByText("Champion models");
    expect(screen.queryByText("No golden set yet")).not.toBeInTheDocument();
  });

  it("takes the person to the review screen", async () => {
    const go = vi.fn();
    show(stats(), go);
    await userEvent.click(await screen.findByRole("button", { name: /Start reviewing/ }));
    expect(go).toHaveBeenCalled();
  });
});
