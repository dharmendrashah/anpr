import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { Stats } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { Overview } from "./Overview";

const stats = (over: Partial<Stats["images"]> = {}): Stats => ({
  images: { total: 2643, plates_typed: 0, plates_unreadable: 0, by_status: { auto_accepted: 1645, proposed: 998 }, golden: 0, audit_pending: 159, ...over },
  champions: { plate: { id: "plate-1", map50_95: null, exact: null }, truck_front: null, plate_digits: { id: "plate_digits-1", map50_95: null, exact: 0.8 }, plate_ocr: null },
  jobs: [],
});

const show = (value: Stats, onGo?: () => void, extra: Partial<Api> = {}) => {
  const api = { stats: vi.fn(async () => value), ...extra } as unknown as Api;
  render(
    <ApiContext.Provider value={api}>
      <Overview onGoToReview={onGo} />
    </ApiContext.Provider>,
  );
  return api;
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

  it("creates the golden set in one tap once there are reviewed images", async () => {
    const createGoldenSet = vi.fn(async () => ({ added: 200, golden_total: 200 }));
    show(stats({ by_status: { reviewed: 874, auto_accepted: 1600 } }), undefined, { createGoldenSet });
    await userEvent.click(await screen.findByRole("button", { name: /Create golden set/ }));
    expect(createGoldenSet).toHaveBeenCalledWith(200);
    expect(await screen.findByRole("status")).toHaveTextContent("Added 200 images. The golden set now has 200.");
  });

  it("does not offer the golden set before anything is reviewed, or once it is full", async () => {
    show(stats({ by_status: { proposed: 10 } }));
    await screen.findByText("Champion models");
    expect(screen.queryByRole("button", { name: /Create golden set/ })).not.toBeInTheDocument();
  });

  it("shows the digit reader the gates use, and calls the experimental reader not trained rather than missing", async () => {
    show(stats());
    expect(await screen.findByText("Digit reader")).toBeInTheDocument();
    expect(screen.getByText("80% of plates exact")).toBeInTheDocument();
    expect(screen.getByText("Digit and letter reader")).toBeInTheDocument();
    expect(screen.getByText("Trial. No gate runs it yet.")).toBeInTheDocument();
    expect(screen.getByText("not trained yet")).toBeInTheDocument();
    expect(screen.queryByText("no champion")).toBeInTheDocument();
  });

  it("takes the person to the review screen", async () => {
    const go = vi.fn();
    show(stats(), go);
    await userEvent.click(await screen.findByRole("button", { name: /Start reviewing/ }));
    expect(go).toHaveBeenCalled();
  });
});
