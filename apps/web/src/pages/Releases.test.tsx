import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { ModelRecord, ReleaseView } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { renderAt } from "../test-utils";

const model = (task: string, id: string, status: ModelRecord["status"] = "champion"): ModelRecord => ({
  id, task, status, created_at: "t", dataset_version: null, parent_id: null, weights_uri: "u", front_exam: null, front_exam_ref: null,
  metrics: task === "plate_digits" ? null : { golden_version: "g", images: 100, map50: 0.9, map50_95: 0.5, per_class_map50_95: {} },
  ocr: task === "plate_digits" ? { golden_version: "g", images: 150, exact: 0.8, digits_exact: 0.8, letters_exact: 0, char_accuracy: 0, by_blur: {}, sure_reads: 0, sure_exact: 0 } : null,
});
const champions = [model("truck_front", "truck_front-1"), model("plate", "plate-1"), model("plate_digits", "plate_digits-1")];

const release = (over: Partial<ReleaseView> = {}): ReleaseView => ({
  version: "1.0.0", notes: "first", status: "released", created_at: "t", released_at: "2026-12-09T10:00:00Z", withdrawn_at: null, pinned_to: [], is_current: true,
  models: { truck_front: { model_id: "truck_front-1", sha256: "a", size_bytes: 1, status: "champion" }, plate: { model_id: "plate-1", sha256: "a", size_bytes: 1, status: "champion" }, plate_digits: { model_id: "plate_digits-1", sha256: "a", size_bytes: 1, status: "champion" } },
  ...over,
});

function show(extra: Partial<Api> = {}, items: ReleaseView[] = [release()], models: ModelRecord[] = champions, url = "/releases") {
  const api = { releases: vi.fn(async () => ({ items })), models: vi.fn(async () => ({ items: models })), edgeStats: vi.fn(async () => ({ hours: 720, events: 0, by_decision: {}, devices: [], releases: [] })), ...extra } as unknown as Api;
  renderAt(url, api);
  return api;
}

describe("Releases page", () => {
  it("lists each release in a table with its models and marks the one running on the gates", async () => {
    show();
    const row = (await screen.findByRole("link", { name: "1.0.0" })).closest("tr") as HTMLElement;
    expect(within(row).getByText("Running on the gates")).toBeInTheDocument();
    expect(within(row).getByText("plate_digits-1")).toBeInTheDocument();
    expect(within(row).getByText("first")).toBeInTheDocument();
  });
  it("marks a pilot with its gate and names that gate on the confirm button", async () => {
    show({}, [release({ version: "1.1.0", status: "draft", is_current: false, pinned_to: ["gate-wb1-left"] })]);
    expect(await screen.findByText("Draft")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Release" }));
    expect(screen.getByRole("button", { name: "Yes, send to gate-wb1-left" })).toBeInTheDocument();
  });

  it("shows a released pilot as a pilot, not as replaced", async () => {
    show({}, [release({ version: "1.1.0", is_current: false, pinned_to: ["gate-wb1-left"] })]);
    expect(await screen.findByText("Pilot on gate-wb1-left")).toBeInTheDocument();
    expect(screen.queryByText("Replaced")).not.toBeInTheDocument();
  });


  it("shows how checked captures went for each release", async () => {
    show({ edgeStats: vi.fn(async () => ({ hours: 720, events: 12, by_decision: {}, devices: [], releases: [
      { release_version: "1.2.0", events: 10, checked: 4, right: 3 },
      { release_version: "1.1.0", events: 2, checked: 0, right: 0 },
      { release_version: "", events: 1, checked: 0, right: 0 },
    ] })) });
    expect(await screen.findByText("3 of 4 (75%)")).toBeInTheDocument();
    expect(screen.getByText("none checked")).toBeInTheDocument();
    expect(screen.getAllByRole("row").filter((r) => r.textContent?.includes("Vehicles"))).toHaveLength(1);
  });

  it("highlights the release named in the address", async () => {
    show({}, [release(), release({ version: "0.9.0", is_current: false, status: "withdrawn" })], champions, "/releases/0.9.0");
    const selected = (await screen.findByRole("link", { name: "0.9.0" })).closest("tr") as HTMLElement;
    expect(selected).toHaveAttribute("aria-current", "true");
    expect((await screen.findByRole("link", { name: "1.0.0" })).closest("tr")).not.toHaveAttribute("aria-current");
  });

  it("says so when the release in the address does not exist", async () => {
    show({}, [release()], champions, "/releases/9.9.9");
    expect(await screen.findByText("There is no release 9.9.9.")).toBeInTheDocument();
  });

  it("suggests the next version and lists the champions it will bundle with their scores", async () => {
    show();
    expect(await screen.findByLabelText("Version")).toHaveValue("1.1.0");
    expect(screen.getByText("80% exact on 150 golden plates")).toBeInTheDocument();
    expect(screen.getAllByText("mAP50-95 0.500")).toHaveLength(2);
  });

  it("creates a draft from the champions and the typed notes", async () => {
    const createRelease = vi.fn(async () => release({ status: "draft", is_current: false, version: "1.1.0" }));
    show({ createRelease });
    await userEvent.type(await screen.findByLabelText("What changed"), " Better digits ");
    await userEvent.click(screen.getByRole("button", { name: "Create draft" }));
    expect(createRelease).toHaveBeenCalledWith({
      version: "1.1.0",
      notes: "Better digits",
      models: { truck_front: "truck_front-1", plate: "plate-1", plate_digits: "plate_digits-1" },
    });
  });

  it("refuses a version that is not higher, before asking the hub", async () => {
    show();
    const field = await screen.findByLabelText("Version");
    await userEvent.clear(field);
    await userEvent.type(field, "1.0.0");
    expect(screen.getByText("Must be higher than 1.0.0")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create draft" })).toBeDisabled();
  });

  it("cannot make a release while a task has no champion, and says what to do", async () => {
    show({}, [], champions.slice(0, 2));
    expect(await screen.findByText(/no model in use yet: promote one on the Training page/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create draft" })).toBeDisabled();
  });

  it("mentions candidates that are waiting to be promoted", async () => {
    show({}, [release()], [...champions, model("plate", "plate-2", "candidate")]);
    expect(await screen.findByText("candidate", { selector: "abbr" })).toBeInTheDocument();
  });

  it("shows the hub's reason when it refuses", async () => {
    show({ createRelease: vi.fn(async () => Promise.reject(new Error("plate-1 is retired: only a champion can be released"))) });
    await userEvent.click(await screen.findByRole("button", { name: "Create draft" }));
    expect(await screen.findByText(/only a champion can be released/)).toBeInTheDocument();
  });

  it("releases a draft only after a second tap", async () => {
    const publishRelease = vi.fn(async () => release());
    show({ publishRelease }, [release({ status: "draft", is_current: false, version: "1.1.0", released_at: null })]);
    await userEvent.click(await screen.findByRole("button", { name: "Release" }));
    expect(publishRelease).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /Yes, send to every gate/ }));
    expect(publishRelease).toHaveBeenCalledWith("1.1.0");
  });

  it("withdraws a release only after a second tap and says it goes back to the previous one", async () => {
    const withdrawRelease = vi.fn(async () => release({ status: "withdrawn" }));
    show({ withdrawRelease });
    await userEvent.click(await screen.findByRole("button", { name: "Withdraw" }));
    expect(withdrawRelease).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /Yes, withdraw and go back to the previous release/ }));
    expect(withdrawRelease).toHaveBeenCalledWith("1.0.0");
  });

  it("warns when a model in a release has since been replaced", async () => {
    show({}, [release({ models: { ...release().models, plate: { model_id: "plate-1", sha256: "a", size_bytes: 1, status: "retired" } } })]);
    const row = (await screen.findByRole("link", { name: "1.0.0" })).closest("tr") as HTMLElement;
    expect(within(row).getByText("now retired")).toBeInTheDocument();
  });

  it("shows an error from the hub instead of an empty page", async () => {
    show({ releases: vi.fn(async () => Promise.reject(new Error("HTTP 500"))) });
    expect(await screen.findByText("HTTP 500")).toBeInTheDocument();
  });
});
