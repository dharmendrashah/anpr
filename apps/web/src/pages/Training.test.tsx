import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { ModelTypeSummary, ModelView } from "../api/types.gen";
import { expectPlainWords, renderAt } from "../test-utils";
import { buildJob } from "./Training";

const candidate: ModelView = {
  id: "plate-abc",
  task: "plate",
  parent_id: null,
  dataset_version: "d1",
  weights_uri: "gs://b/w.pt",
  created_at: "2026-12-04T00:00:00Z",
  status: "candidate",
  metrics: null,
  ocr: null,
  front_exam: null,
  front_exam_ref: null,
  promoted_at: null,
  promoted_by: null,
  promotion: null,
  version: 1,
  released_in: [],
};

const summary = (task: string, label: string, over: Partial<ModelTypeSummary> = {}): ModelTypeSummary => ({
  task, label, does: `${label} does its job`, kind: "finder", trained_here: true, train_job: "train", in_bundle: true, auto_train: true,
  auto_promote: false, score_label: "Score", chosen: null, newest_candidate: null, ready_candidate: null, on_gates: null,
  chosen_not_released: false, ...over,
});

const types = (over: Record<string, Partial<ModelTypeSummary>> = {}): ModelTypeSummary[] => [
  summary("truck_front", "Vehicle front finder", over["truck_front"]),
  summary("plate", "Plate finder", over["plate"]),
  summary("plate_digits", "Digit reader", { kind: "reader", train_job: "train_digits", auto_train: false, ...over["plate_digits"] }),
  summary("plate_ocr", "Digit and letter reader", { kind: "reader", train_job: "train_ocr", in_bundle: false, auto_train: false, ...over["plate_ocr"] }),
];

function fakeApi(): Api {
  return {
    jobs: vi.fn(async () => ({ items: [] })),
    modelTypes: vi.fn(async () => ({ items: types() })),
    createJob: vi.fn(async () => ({ job: { id: "j1" }, worker: "g2-standard-4 in asia-south1-b" })),
  } as unknown as Api;
}

const show = (api: Api, url = "/training") => renderAt(url, api);

describe("buildJob", () => {
  const form = { task: "plate", epochs: 30, confidence: 0.8, prefix: "gs://b/images/" };

  it("builds the request for each kind", () => {
    expect(buildJob("train", form)).toEqual({ kind: "train", params: { task: "plate", epochs: 30 } });
    expect(buildJob("train_ocr", form)).toEqual({ kind: "train_ocr", params: { epochs: 30 } });
    expect(buildJob("train_digits", form)).toEqual({ kind: "train_digits", params: { epochs: 30 } });
    expect(buildJob("tidy", form)).toEqual({ kind: "tidy", params: {} });
    expect(buildJob("ingest", form)).toEqual({ kind: "ingest", params: { prefix: "gs://b/images/" } });
    expect(buildJob("prelabel", form)).toEqual({
      kind: "prelabel",
      params: { device: "0", auto_accept_min_confidence: 0.8 },
    });
  });
});

const finished = (result: Record<string, unknown>) => ({
  id: "run3", kind: "train" as const, status: "succeeded" as const, params: { task: "plate", epochs: 50 },
  created_at: "2026-12-05T20:51:00Z", started_at: null, finished_at: null, message: "", attempts: 1,
  launched_at: null, progress: null, result,
});

describe("Training", () => {
  it("lists the four models in the order a vehicle goes through them, each linking to its page", async () => {
    show(fakeApi());
    const rows = await screen.findAllByRole("link", { name: /finder|reader/ });
    expect(rows.map((link) => link.textContent)).toEqual(["Vehicle front finder", "Plate finder", "Digit reader", "Digit and letter reader"]);
    expect(rows[1]).toHaveAttribute("href", "/training/plate");
  });

  it("uses the plain names for models and states", async () => {
    show(fakeApi());
    await screen.findByRole("link", { name: "Plate finder" });
    expectPlainWords();
  });

  it("shows for each model what is chosen, the newest run, and what the gates run", async () => {
    const api = fakeApi();
    const chosen = { ...candidate, id: "plate-c", status: "champion" as const, version: 2, metrics: { golden_version: "g", images: 200, map50: 0.9, map50_95: 0.575, per_class_map50_95: {} } };
    const newest = { ...candidate, version: 3, promotion: { promoted: false, reasons: ["gain too small"] }, metrics: { golden_version: "g", images: 200, map50: 0.9, map50_95: 0.537, per_class_map50_95: {} } };
    api.modelTypes = vi.fn(async () => ({
      items: types({ plate: { chosen, newest_candidate: newest, on_gates: { release: "1.2.0", model_id: "plate-a", model_version: 1 }, chosen_not_released: true } }),
    }));
    show(api);
    const row = (await screen.findByRole("link", { name: "Plate finder" })).closest("tr");
    expect(row).not.toBeNull();
    const cells = within(row as HTMLElement);
    expect(cells.getByText("Score 0.575")).toBeInTheDocument();
    expect(cells.getByText(/v3:/)).toBeInTheDocument();
    expect(cells.getByText("Not better yet")).toBeInTheDocument();
    expect(cells.getByText(/in release 1.2.0/)).toBeInTheDocument();
    expect(cells.getByText("A newer model is chosen but not released.")).toBeInTheDocument();
  });

  it("says a model that passed is better than the chosen one, and a model with nothing waiting says so", async () => {
    const api = fakeApi();
    const ready = { ...candidate, metrics: { golden_version: "g", images: 200, map50: 0.9, map50_95: 0.6, per_class_map50_95: {} }, promotion: { promoted: true, reasons: [] } };
    api.modelTypes = vi.fn(async () => ({ items: types({ plate: { newest_candidate: ready } }) }));
    show(api);
    expect(await screen.findByText("Better than the chosen model")).toBeInTheDocument();
    expect(screen.getAllByText("No run waiting").length).toBeGreaterThan(0);
  });

  it("has a Train link for each of the four models and says the trial reader is in no release", async () => {
    show(fakeApi());
    expect(await screen.findByText("Trial. No gate runs it. The gates read plates with the Digit reader.")).toBeInTheDocument();
    expect(screen.queryByText("Trained outside the hub for now")).not.toBeInTheDocument();
    expect(screen.getByText("Trial. No gate runs it. The gates read plates with the Digit reader.")).toBeInTheDocument();
    expect(screen.getByText("Not in a release. No gate runs it yet.")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Train" })).toHaveLength(4);
  });

  it("has no Kind select and no train options: training is started on the model page", async () => {
    show(fakeApi());
    await screen.findByText("Data jobs");
    expect(screen.queryByLabelText("Kind")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Epochs")).not.toBeInTheDocument();
    expect(within(screen.getByLabelText("Job")).getAllByRole("option")).toHaveLength(3);
  });

  it("starts a data job and says where it runs", async () => {
    const api = fakeApi();
    show(api);
    await userEvent.click(await screen.findByRole("button", { name: "Start" }));
    expect(api.createJob).toHaveBeenCalledWith({ kind: "tidy", params: {} });
    expect(await screen.findByRole("status")).toHaveTextContent("Job j1 started on g2-standard-4 in asia-south1-b.");
  });

  it("shows why a job could not start", async () => {
    const api = fakeApi();
    vi.mocked(api.createJob).mockRejectedValueOnce(new Error("job x is still running"));
    show(api);
    await userEvent.click(await screen.findByRole("button", { name: "Start" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("job x is still running");
  });

  it("opens the data job form already set up from the address and ignores one it does not know", async () => {
    show(fakeApi(), "/training?kind=ingest");
    expect(await screen.findByLabelText("Job")).toHaveValue("ingest");
  });

  it("falls back to the tidy job for an unknown kind in the address", async () => {
    show(fakeApi(), "/training?kind=bogus");
    expect(await screen.findByLabelText("Job")).toHaveValue("tidy");
  });

  it("keeps the data job in the address", async () => {
    show(fakeApi());
    await userEvent.selectOptions(await screen.findByLabelText("Job"), "prelabel");
    expect(screen.getByTestId("where")).toHaveTextContent("kind=prelabel");
  });

  it("shows a running training job with its progress, pace and expected finish", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-12-05T20:42:00Z"));
    const api = fakeApi();
    vi.mocked(api.jobs).mockResolvedValue({
      items: [
        {
          id: "run1", kind: "train", status: "running", params: { task: "plate", epochs: 40 },
          created_at: "2026-12-05T20:28:00Z", started_at: "2026-12-05T20:29:23Z", finished_at: null,
          message: "", result: {}, attempts: 1, launched_at: null,
          progress: { stage: "training", step: 27, total: 40, stage_started_at: "2026-12-05T20:33:00Z", updated_at: "2026-12-05T20:42:00Z" },
        },
      ],
    });
    show(api);
    expect(await screen.findByText(/Epoch 27 of 40, about 20 s per epoch/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Training progress" })).toBeInTheDocument();
    expect(screen.getByText("68%")).toBeInTheDocument();
    expect(screen.getByText(/Train the plate finder \(run1\)/)).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("says when a job was restarted because its machine was reclaimed", async () => {
    const api = fakeApi();
    vi.mocked(api.jobs).mockResolvedValue({
      items: [
        {
          id: "run2", kind: "train", status: "queued", params: { task: "truck_front", epochs: 50 },
          created_at: "2026-12-05T20:51:00Z", started_at: null, finished_at: null,
          message: "restarted (attempt 2): the worker machine was lost", result: {}, attempts: 2,
          launched_at: "2026-12-05T21:12:00Z", progress: null,
        },
      ],
    });
    show(api);
    expect(await screen.findByText(/Attempt 2 of 3: the earlier machine was reclaimed/)).toBeInTheDocument();
  });

  it("says in plain words what a finished run did", async () => {
    const api = fakeApi();
    vi.mocked(api.jobs).mockResolvedValue({ items: [finished({ model_id: "plate-new", map50_95: 0.5371, gate: { promote: false, reasons: ["gain too small"] } })] });
    show(api);
    expect(await screen.findByText(/New model plate-new, scored 0.537. Not better than the chosen model: gain too small./)).toBeInTheDocument();
    expect(screen.getByText("Train the plate finder")).toBeInTheDocument();
  });

  it("explains the golden set on hover", async () => {
    show(fakeApi());
    expect((await screen.findAllByText("golden set", { selector: "abbr" }))[0]).toHaveAttribute("title", expect.stringContaining("never learn from"));
  });
});
