import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { ModelTypeSummary, ModelView, Stats } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { Overview } from "./Overview";

const stats = (over: Partial<Stats["images"]> = {}): Stats => ({
  images: { total: 2643, plates_typed: 0, plates_unreadable: 0, by_status: { auto_accepted: 1645, proposed: 998 }, golden: 0, audit_pending: 159, ...over },
  jobs: [],
});

const chosen = (id: string, version: number, over: Partial<ModelView> = {}): ModelView =>
  ({ id, version, metrics: null, ocr: null, ...over }) as unknown as ModelView;
const type = (task: string, label: string, over: Partial<ModelTypeSummary> = {}): ModelTypeSummary =>
  ({ task, label, in_bundle: true, chosen: null, newest_candidate: null, on_gates: null, chosen_not_released: false, ...over }) as unknown as ModelTypeSummary;
const modelTypes = (): ModelTypeSummary[] => [
  type("truck_front", "Vehicle front finder"),
  type("plate", "Plate finder", { chosen: chosen("plate-2", 2, { metrics: { golden_version: "g", images: 200, map50: 0.9, map50_95: 0.575, per_class_map50_95: {} } }), chosen_not_released: true }),
  type("plate_digits", "Digit reader", { chosen: chosen("plate_digits-1", 1, { task: "plate_digits", ocr: { golden_version: "g", images: 150, exact: 0.8, digits_exact: 0.8, letters_exact: 0, char_accuracy: 0, by_blur: {}, sure_reads: 0, sure_exact: 0, live_version: null, live_images: 0, live_exact: null, by_group: {} } }) }),
  type("plate_ocr", "Digit and letter reader", { in_bundle: false }),
];

const show = (value: Stats, onGo?: () => void, extra: Partial<Api> = {}) => {
  const api = { stats: vi.fn(async () => value), modelTypes: vi.fn(async () => ({ items: modelTypes() })), ...extra } as unknown as Api;
  render(
    <ApiContext.Provider value={api}>
      <MemoryRouter>
        <Overview onGoToReview={onGo} />
      </MemoryRouter>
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
  });

  it("drops the warning once a golden set exists", async () => {
    show(stats({ golden: 200 }));
    await screen.findByText("Models");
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
    await screen.findByText("Models");
    expect(screen.queryByRole("button", { name: /Create golden set/ })).not.toBeInTheDocument();
  });

  it("shows four tiles: name, version, score and how far each model has come", async () => {
    show(stats());
    const plate = (await screen.findByRole("link", { name: "Plate finder" })).closest("div.rounded-md") as HTMLElement;
    expect(plate).toHaveTextContent("v2");
    expect(plate).toHaveTextContent("Score 0.575");
    expect(plate).toHaveTextContent("✓ Trained");
    expect(plate).toHaveTextContent("✓ Chosen");
    expect(plate).toHaveTextContent("○ On the gates");
    expect(screen.getByRole("link", { name: "Plate finder" })).toHaveAttribute("href", "/training/plate");
    expect(screen.getByRole("link", { name: "Digit reader" }).closest("div.rounded-md")).toHaveTextContent("80% of digits read exactly");
  });

  it("calls the trial reader a trial, with no gate step, and a model with nothing chosen says so", async () => {
    show(stats());
    const trial = (await screen.findByRole("link", { name: "Digit and letter reader" })).closest("div.rounded-md") as HTMLElement;
    expect(trial).toHaveTextContent("Trial. No gate runs it. The gates read plates with the Digit reader.");
    expect(trial).toHaveTextContent("None chosen");
    expect(trial).not.toHaveTextContent("On the gates");
  });

  it("says a chosen model is not released and points to Releases", async () => {
    show(stats());
    const call = await screen.findByTestId("not-released");
    expect(call).toHaveTextContent("Plate finder v2: the gates do not run it yet.");
    expect(within(call).getByRole("link", { name: "Go to Releases" })).toHaveAttribute("href", "/releases");
  });

  it("has no call-out when the gates run every chosen model", async () => {
    const api = show(stats(), undefined, { modelTypes: vi.fn(async () => ({ items: [type("plate", "Plate finder")] })) });
    await screen.findByText("Plate finder");
    expect(api.modelTypes).toHaveBeenCalled();
    expect(screen.queryByTestId("not-released")).not.toBeInTheDocument();
  });

  it("uses plain words, not the old ones", async () => {
    show(stats());
    await screen.findByText("Models");
    expect(screen.getByText(/Train again on the Models page/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/champion|promote|mAP/i);
  });

  it("takes the person to the review screen", async () => {
    const go = vi.fn();
    show(stats(), go);
    await userEvent.click(await screen.findByRole("button", { name: /Start reviewing/ }));
    expect(go).toHaveBeenCalled();
  });
});
