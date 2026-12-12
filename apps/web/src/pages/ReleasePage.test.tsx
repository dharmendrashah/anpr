import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { ModelTypeSummary, ModelView, ReleaseView } from "../api/types.gen";
import { expectPlainWords, renderAt } from "../test-utils";
import { baselineFor } from "./ReleasePage";

const file = (id: string, status: "champion" | "retired" | "candidate" | null = "champion") => ({ model_id: id, sha256: "a", size_bytes: 1, status });
const bundle = (plate: string, status: "champion" | "retired" | "candidate" | null = "champion") => ({
  truck_front: file("f1"), plate: file(plate, status), plate_digits: file("d1"),
});
const release = (version: string, over: Partial<ReleaseView> = {}): ReleaseView => ({
  version, notes: `notes ${version}`, status: "released", created_at: "t", released_at: "2026-12-09T10:00:00Z", withdrawn_at: null,
  pinned_to: [], is_current: false, models: bundle("p1"), ...over,
});
const view = (id: string, version: number, task = "plate"): ModelView =>
  ({ id, task, version, status: "champion", metrics: { golden_version: "g", images: 200, map50: 0.9, map50_95: 0.5 + version / 100, per_class_map50_95: {} }, ocr: null, released_in: [] }) as unknown as ModelView;
const type = (task: string, label: string, chosen: string): ModelTypeSummary =>
  ({ task, label, in_bundle: true, chosen: view(chosen, 1, task), on_gates: null }) as unknown as ModelTypeSummary;
const types = (plate = "p2"): ModelTypeSummary[] => [type("truck_front", "Vehicle front finder", "f1"), type("plate", "Plate finder", plate), type("plate_digits", "Digit reader", "d1")];

function show(items: ReleaseView[], url: string, extra: Partial<Api> = {}) {
  const api = {
    releases: vi.fn(async () => ({ items })),
    models: vi.fn(async () => ({ items: [view("f1", 1, "truck_front"), view("p1", 1), view("p2", 2), view("d1", 1, "plate_digits")] })),
    modelTypes: vi.fn(async () => ({ items: types() })),
    edgeStats: vi.fn(async () => ({ hours: 720, events: 0, by_decision: {}, devices: [], releases: [] })),
    ...extra,
  } as unknown as Api;
  renderAt(url, api);
  return api;
}

const live = release("1.0.0", { is_current: true });
const draft = (plate = "p2") => release("1.1.0", { status: "draft", released_at: null, models: bundle(plate) });

describe("a release's page", () => {
  it("shows what changed against the release on the gates, model by model", async () => {
    show([live, draft()], "/releases/1.1.0");
    expect(await screen.findByRole("heading", { name: "Release 1.1.0" })).toBeInTheDocument();
    expect(screen.getByText("What changed since release 1.0.0")).toBeInTheDocument();
    const plate = screen.getByRole("link", { name: "Plate finder" }).closest("tr") as HTMLElement;
    expect(within(plate).getByText("v1")).toBeInTheDocument();
    expect(within(plate).getByText("v2")).toBeInTheDocument();
    expect(within(plate).getByText("Changed")).toBeInTheDocument();
    const front = screen.getByRole("link", { name: "Vehicle front finder" }).closest("tr") as HTMLElement;
    expect(within(front).getByText("Same")).toBeInTheDocument();
  });

  it("releases a draft only after a second press", async () => {
    const api = show([live, draft()], "/releases/1.1.0", { publishRelease: vi.fn(async () => draft()) });
    await userEvent.click(await screen.findByRole("button", { name: "Release" }));
    expect(api.publishRelease).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Yes, send to every gate" }));
    expect(api.publishRelease).toHaveBeenCalledWith("1.1.0");
  });

  it("will not release a stale draft and offers Rebuild draft", async () => {
    const withdrawRelease = vi.fn(async () => draft());
    const createRelease = vi.fn(async () => draft());
    show([live, draft("p1")], "/releases/1.1.0", { withdrawRelease, createRelease });
    expect(await screen.findByTestId("stale")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Release" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Rebuild draft" }));
    await waitFor(() => expect(createRelease).toHaveBeenCalled());
    expect(withdrawRelease).toHaveBeenCalledWith("1.1.0");
    expect(createRelease).toHaveBeenCalledWith({ version: "1.2.0", notes: "notes 1.1.0", models: { truck_front: "f1", plate: "p2", plate_digits: "d1" } });
  });

  it("flags a replaced model in a released release", async () => {
    show([release("1.0.0", { is_current: true, models: bundle("p1", "retired") })], "/releases/1.0.0");
    expect(await screen.findByText("replaced since")).toBeInTheDocument();
    expectPlainWords();
  });

  it("withdraws a released release after a second press and says it goes back to the previous one", async () => {
    const api = show([release("0.9.0"), live], "/releases/1.0.0", { withdrawRelease: vi.fn(async () => live) });
    await userEvent.click(await screen.findByRole("button", { name: "Withdraw" }));
    expect(api.withdrawRelease).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Yes, withdraw and go back to the previous release" }));
    expect(api.withdrawRelease).toHaveBeenCalledWith("1.0.0");
  });

  it("shows how the gates did on this release only", async () => {
    show([live], "/releases/1.0.0", {
      edgeStats: vi.fn(async () => ({ hours: 720, events: 12, by_decision: {}, devices: [], releases: [
        { release_version: "1.0.0", events: 10, checked: 4, right: 3, corrected: 1, not_front: 0, unreadable: 0, by_device: [] },
        { release_version: "0.9.0", events: 2, checked: 2, right: 2, corrected: 0, not_front: 0, unreadable: 0, by_device: [] },
      ] })),
    });
    expect(await screen.findByText("3 of 4 (75%)")).toBeInTheDocument();
    expect(screen.queryByText("2 of 2 (100%)")).not.toBeInTheDocument();
  });

  it("says so for a release that does not exist", async () => {
    show([live], "/releases/9.9.9");
    expect(await screen.findByText("There is no release 9.9.9.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Releases" })).toHaveAttribute("href", "/releases");
  });

  it("does not offer a pilot draft Rebuild draft, only Discard", async () => {
    show([live, release("1.1.0", { status: "draft", released_at: null, pinned_to: ["gate-a"], models: bundle("p1", "retired") })], "/releases/1.1.0");
    expect(await screen.findByText("A pilot for gate-a only.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Release" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Rebuild draft" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Discard" })).toBeInTheDocument();
  });
});

describe("the release the gates ran before", () => {
  it("is the current one for a draft, and the one before for the current one", () => {
    const old = release("0.9.0");
    const now = release("1.0.0", { is_current: true });
    expect(baselineFor(draft(), [old, now])?.version).toBe("1.0.0");
    expect(baselineFor(now, [old, now])?.version).toBe("0.9.0");
    expect(baselineFor(old, [old])).toBeNull();
  });
});
