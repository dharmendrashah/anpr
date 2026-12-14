import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { ModelTypeSummary, ModelView, Verdict } from "../api/types.gen";
import { expectPlainWords, renderAt } from "../test-utils";

const scored = (score: number) => ({ golden_version: "gold1234abcd", images: 200, map50: 0.9, map50_95: score, per_class_map50_95: {} });

const model = (id: string, version: number, status: ModelView["status"], over: Partial<ModelView> = {}): ModelView => ({
  id, task: "plate", parent_id: null, dataset_version: null, weights_uri: "gs://m", created_at: `2026-12-0${version}T00:00:00Z`, status,
  metrics: scored(0.5 + version / 100), ocr: null, front_exam: null, front_exam_ref: null, promoted_at: null, promoted_by: null,
  promotion: null, version, released_in: [], ...over,
});

const summary = (over: Partial<ModelTypeSummary> = {}): ModelTypeSummary => ({
  task: "plate", label: "Plate finder", does: "Finds the number plate", kind: "finder", trained_here: true, train_job: "train",
  in_bundle: true, auto_train: true, auto_promote: false, score_label: "Score", chosen: null, newest_candidate: null,
  ready_candidate: null, on_gates: null, chosen_not_released: false, ...over,
});

const passes: Verdict = {
  passes: true, headline: "Better by 0.021 finder score. No class got worse.", reasons: [], images: 200,
  measures: [
    { label: "Score", unit: "score", base: 0.554, other: 0.575, worse: false },
    { label: "Class plate", unit: "score", base: 0.9, other: 0.8, worse: true },
    { label: "Class rear_side", unit: "score", base: null, other: 0.7, worse: false },
  ],
};

function api(over: { versions?: ModelView[]; type?: ModelTypeSummary; verdict?: Verdict } = {}): Api {
  const old = model("plate-a", 1, "champion");
  const next = model("plate-b", 2, "candidate");
  const versions = over.versions ?? [old, next];
  return {
    modelTypes: vi.fn(async () => ({ items: [over.type ?? summary({ chosen: old, newest_candidate: next })] })),
    models: vi.fn(async () => ({ items: versions })),
    jobs: vi.fn(async () => ({ items: [] })),
    compareModels: vi.fn(async () => over.verdict ?? passes),
    promote: vi.fn(async () => ({ promoted: true, reasons: [] })),
    putBack: vi.fn(async () => ({ promoted: true, reasons: [] })),
    choose: vi.fn(async () => ({ promoted: true, reasons: [] })),
    createJob: vi.fn(async () => ({ job: { id: "j9" }, worker: "g2 in asia-south1-b" })),
    trainingTally: vi.fn(async () => ({ waiting: 9, auto_train_min: 100 })),
  } as unknown as Api;
}

const show = (fake: Api, url = "/training/plate") => renderAt(url, fake);

describe("a model's page", () => {
  it("judges the newest run against the chosen model in one sentence, with a Promote button", async () => {
    const fake = api();
    show(fake);
    expect(await screen.findByText("Better by 0.021 finder score. No class got worse.")).toBeInTheDocument();
    expect(fake.compareModels).toHaveBeenCalledWith("plate-b", "plate-a");
    await userEvent.click(screen.getByRole("button", { name: "Promote" }));
    expect(fake.promote).toHaveBeenCalledWith("plate-b");
    expect(await screen.findByRole("status")).toHaveTextContent("v2 is now the chosen model.");
  });

  it("shows the numbers side by side, marks what got worse, and says when a class has no number to compare", async () => {
    show(api());
    const table = (await screen.findByRole("columnheader", { name: "Measure" })).closest("table");
    const rows = within(table as HTMLElement).getAllByRole("row");
    expect(within(rows[1] as HTMLElement).getByText("0.554")).toBeInTheDocument();
    expect(within(rows[2] as HTMLElement).getByText("worse")).toBeInTheDocument();
    expect(within(rows[3] as HTMLElement).getByText("not comparable")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "The two models side by side on each measure" })).toBeInTheDocument();
    expect(screen.getByText(/Scored on 200 pictures/)).toBeInTheDocument();
  });

  it("cannot be promoted when the verdict says no, and gives the reason", async () => {
    show(api({ verdict: { passes: false, headline: "Not better: finder score gain +0.0040 is below the +0.0050 needed.", reasons: ["x"], images: 200, measures: [] } }));
    expect(await screen.findByText(/is below the \+0.0050 needed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Promote" })).toBeDisabled();
  });

  it("puts a replaced model back in use on a click", async () => {
    const replaced = model("plate-a", 1, "retired");
    const current = model("plate-b", 2, "champion");
    const fake = api({ versions: [replaced, current], type: summary({ chosen: current }) });
    show(fake, "/training/plate?model=plate-a");
    await userEvent.click(await screen.findByRole("button", { name: "Put back in use" }));
    expect(fake.putBack).toHaveBeenCalledWith("plate-a");
    expect(fake.compareModels).toHaveBeenCalledWith("plate-a", "plate-b");
    expect(await screen.findByRole("status")).toHaveTextContent("v1 is the chosen model again.");
  });

  it("says the chosen model is the chosen model and offers no button", async () => {
    const current = model("plate-b", 2, "champion");
    const fake = api({ versions: [current], type: summary({ chosen: current }) });
    show(fake);
    expect(await screen.findByTestId("verdict")).toHaveTextContent("This is the chosen model. It is not in a release yet.");
    expect(screen.queryByRole("button", { name: "Promote" })).not.toBeInTheDocument();
    expect(fake.compareModels).not.toHaveBeenCalled();
  });

  it("lists the versions newest first with number, status, score, golden set and where they run", async () => {
    const old = model("plate-a", 1, "retired", { released_in: ["1.2.0"] });
    const mid = model("plate-b", 2, "champion");
    const fake = api({ versions: [old, mid, model("plate-c", 3, "candidate")], type: summary({ chosen: mid }) });
    show(fake);
    const rows = (await screen.findAllByRole("row")).filter((row) => within(row).queryByText(/^v\d$/));
    expect(rows.map((row) => within(row).getByText(/^v\d$/).textContent)).toEqual(["v3", "v2", "v1"]);
    expect(within(rows[2] as HTMLElement).getByText("Replaced")).toBeInTheDocument();
    expect(within(rows[2] as HTMLElement).getByText("release 1.2.0")).toBeInTheDocument();
    expect(within(rows[0] as HTMLElement).getByText("gold1234")).toBeInTheDocument();
    expect(within(rows[0] as HTMLElement).getByText("added by hand")).toBeInTheDocument();
    expectPlainWords();
  });

  it("links a version by its address and opens that version from the address", async () => {
    const fake = api();
    show(fake, "/training/plate?model=plate-a");
    expect(await screen.findByTestId("verdict")).toHaveTextContent("This is the chosen model.");
  });

  it("names the run that made a version and shows a run that made nothing", async () => {
    const fake = api();
    vi.mocked(fake.jobs).mockResolvedValue({
      items: [
        { id: "r1", kind: "train", status: "succeeded", params: { task: "plate" }, created_at: "t", started_at: null, finished_at: null, message: "", attempts: 1, launched_at: null, progress: null, result: { model_id: "plate-b" } },
        { id: "r2", kind: "train", status: "failed", params: { task: "plate" }, created_at: "t", started_at: null, finished_at: null, message: "out of memory", attempts: 1, launched_at: null, progress: null, result: {} },
      ],
    });
    show(fake);
    expect(await screen.findByText("run r1")).toBeInTheDocument();
    expect(screen.getByText("Run r2")).toBeInTheDocument();
    expect(screen.getByText("out of memory")).toBeInTheDocument();
  });

  it("starts a training run for this model from its own form", async () => {
    const fake = api();
    show(fake);
    await userEvent.click(await screen.findByRole("button", { name: "Start" }));
    expect(fake.createJob).toHaveBeenCalledWith({ kind: "train", params: { task: "plate", epochs: 50 } });
    expect(await screen.findByText(/Job j9 started/)).toBeInTheDocument();
    expect(screen.getByTestId("pool-warning")).toHaveTextContent("Up to 9 checked pictures are waiting");
    expect(screen.getByTestId("auto-train")).toHaveTextContent("when 100 checked pictures are waiting");
    expect(screen.getByText(/Estimated time: about 23 min/)).toBeInTheDocument();
  });

  it("says when a run may choose its own result", async () => {
    show(api());
    expect(await screen.findByTestId("auto-train")).toHaveTextContent("The new model is never promoted by it.");
    cleanup();
    show(api({ type: summary({ auto_promote: true }) }));
    expect(await screen.findByText(/becomes the chosen model by itself/)).toBeInTheDocument();
  });

  it("shows why a promote the hub refused", async () => {
    const fake = api();
    fake.promote = vi.fn(async () => {
      throw new Error("a plate finder run is still going");
    });
    show(fake);
    await userEvent.click(await screen.findByRole("button", { name: "Promote" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("a plate finder run is still going");
  });

  it("trains the digit and letter reader with its own length and warns that choosing it stops new golden pictures", async () => {
    const fake = api({ versions: [], type: summary({ task: "plate_ocr", label: "Digit and letter reader", kind: "reader", train_job: "train_ocr", in_bundle: false, auto_train: false }) });
    show(fake, "/training/plate_ocr");
    expect(await screen.findByText("Trial. No gate runs it. The gates read plates with the Digit reader.")).toBeInTheDocument();
    expect(screen.getByTestId("golden-freeze")).toHaveTextContent("no new pictures can be added to the golden set");
    expect(screen.getByLabelText("Epochs")).toHaveValue(120);
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(fake.createJob).toHaveBeenCalledWith({ kind: "train_ocr", params: { epochs: 120 } });
  });

  it("trains the digit reader with its own job and a shorter default length", async () => {
    const fake = api({ versions: [], type: summary({ task: "plate_digits", label: "Digit reader", kind: "reader", train_job: "train_digits", auto_train: false }) });
    show(fake, "/training/plate_digits");
    expect(await screen.findByLabelText("Epochs")).toHaveValue(30);
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(fake.createJob).toHaveBeenCalledWith({ kind: "train_digits", params: { epochs: 30 } });
    expect(screen.queryByTestId("golden-freeze")).not.toBeInTheDocument();
  });

  it("lets a person choose a version the checks would refuse, after a warning", async () => {
    const fake = api({ verdict: { passes: false, headline: "Not better.", reasons: ["x"], images: 200, measures: [] } });
    const sure = vi.spyOn(window, "confirm").mockReturnValue(true);
    show(fake);
    await userEvent.click(await screen.findByRole("button", { name: "Choose v2" }));
    expect(sure).toHaveBeenCalledWith(expect.stringContaining("without the checks"));
    expect(fake.choose).toHaveBeenCalledWith("plate-b");
    expect(await screen.findByRole("status")).toHaveTextContent("v2 is now the chosen model.");
    expectPlainWords();
  });

  it("chooses nothing when the person says no, and offers no Choose on the chosen version", async () => {
    const fake = api();
    vi.spyOn(window, "confirm").mockReturnValue(false);
    show(fake);
    expect(screen.queryByRole("button", { name: "Choose v1" })).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Choose v2" }));
    expect(fake.choose).not.toHaveBeenCalled();
  });

  it("warns that a version scored on another golden set cannot be compared yet", async () => {
    const other = model("plate-b", 2, "candidate", { metrics: { ...scored(0.7), golden_version: "other999" } });
    const fake = api({ versions: [model("plate-a", 1, "champion"), other], type: summary({ chosen: model("plate-a", 1, "champion"), newest_candidate: other }) });
    const sure = vi.spyOn(window, "confirm").mockReturnValue(false);
    show(fake);
    await userEvent.click(await screen.findByRole("button", { name: "Choose v2" }));
    expect(sure).toHaveBeenCalledWith(expect.stringContaining("different golden set"));
  });

  it("shows why a choice the hub refused", async () => {
    const fake = api();
    fake.choose = vi.fn(async () => {
      throw new Error("the versions are being measured again; wait for it");
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    show(fake);
    await userEvent.click(await screen.findByRole("button", { name: "Choose v2" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("being measured again");
  });

  it("measures one version again on today's golden set from its row", async () => {
    const fake = api();
    show(fake);
    await userEvent.click(await screen.findByRole("button", { name: "Measure v1 again" }));
    expect(fake.createJob).toHaveBeenCalledWith({ kind: "rescore", params: { task: "plate", model_ids: ["plate-a"] } });
    expect(await screen.findByRole("status")).toHaveTextContent("Measuring 1 version again on the golden set (job j9)");
  });

  it("measures every version again with one button, and waits while that runs", async () => {
    const fake = api();
    show(fake);
    await userEvent.click(await screen.findByRole("button", { name: "Measure all versions again" }));
    expect(fake.createJob).toHaveBeenCalledWith({ kind: "rescore", params: { task: "plate", model_ids: [] } });
    vi.mocked(fake.jobs).mockResolvedValue({
      items: [{ id: "m1", kind: "rescore", status: "running", params: { task: "plate" }, created_at: "t", started_at: null, finished_at: null, message: "", attempts: 1, launched_at: null, progress: null, result: {} }],
    });
    expect(await screen.findByTestId("measuring", {}, { timeout: 12000 })).toHaveTextContent("job m1");
    expect(screen.getByRole("button", { name: "Measure v1 again" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Measure all versions again" })).toBeDisabled();
    expectPlainWords();
  }, 15000);

  it("says when measuring again failed", async () => {
    const fake = api();
    vi.mocked(fake.jobs).mockResolvedValue({
      items: [{ id: "m1", kind: "rescore", status: "failed", params: { task: "plate" }, created_at: "t", started_at: null, finished_at: null, message: "there is no golden set to measure on", attempts: 1, launched_at: null, progress: null, result: {} }],
    });
    show(fake);
    expect(await screen.findByRole("alert")).toHaveTextContent("Measuring again failed: there is no golden set to measure on");
  });

  it("does not offer to measure the trial reader again", async () => {
    const fake = api({ versions: [model("ocr-a", 1, "candidate", { task: "plate_ocr" })], type: summary({ task: "plate_ocr", label: "Digit and letter reader", kind: "reader", train_job: "train_ocr", in_bundle: false }) });
    show(fake, "/training/plate_ocr");
    await screen.findByRole("button", { name: "Choose v1" });
    expect(screen.queryByRole("button", { name: /Measure/ })).not.toBeInTheDocument();
  });

  it("says a model that has no training job here is trained outside the hub", async () => {
    const fake = api({ versions: [], type: summary({ task: "plate_digits", label: "Digit reader", kind: "reader", trained_here: false, train_job: null, auto_train: false }) });
    show(fake, "/training/plate_digits");
    expect(await screen.findByTestId("not-trained-here")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start" })).not.toBeInTheDocument();
  });

  it("shows the front exam and a way to the pilot on the vehicle front finder", async () => {
    const front = model("front-a", 1, "candidate", { task: "truck_front" });
    const fake = api({ versions: [front], type: summary({ task: "truck_front", label: "Vehicle front finder", newest_candidate: front }) });
    show(fake, "/training/truck_front");
    expect(await screen.findByTestId("front-exam")).toHaveTextContent("Front exam: not run.");
    expect(screen.getByRole("link", { name: "Releases" })).toHaveAttribute("href", "/releases");
  });

  it("says there is no such model for an unknown code", async () => {
    show(api(), "/training/rear_side");
    expect(await screen.findByText("No such model")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("link", { name: "Back to the four models" })).toHaveAttribute("href", "/training"));
  });
});
