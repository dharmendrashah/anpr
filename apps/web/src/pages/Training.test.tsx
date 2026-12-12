import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { ModelView } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { renderAt } from "../test-utils";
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

function fakeApi(): Api {
  return {
    jobs: vi.fn(async () => ({ items: [] })),
    models: vi.fn(async () => ({ items: [candidate] })),
    createJob: vi.fn(async () => ({ job: { id: "j1" }, worker: "g2-standard-4 in asia-south1-b" })),
    trainingTally: vi.fn(async () => ({ added_today: 4, waiting: 9, front_negatives: 40, front_negatives_needed: 75, exam_images: 25 })),
    promote: vi.fn(async () => ({ promoted: false, reasons: ["no golden metrics"] })),
  } as unknown as Api;
}

const show = (api: Api, url = "/training") => renderAt(url, api);

describe("buildJob", () => {
  const form = { task: "plate", epochs: 30, confidence: 0.8, prefix: "gs://b/images/" };

  it("builds the request for each kind", () => {
    expect(buildJob("train", form)).toEqual({ kind: "train", params: { task: "plate", epochs: 30 } });
    expect(buildJob("tidy", form)).toEqual({ kind: "tidy", params: {} });
    expect(buildJob("ingest", form)).toEqual({ kind: "ingest", params: { prefix: "gs://b/images/" } });
    expect(buildJob("prelabel", form)).toEqual({
      kind: "prelabel",
      params: { device: "0", auto_accept_min_confidence: 0.8 },
    });
  });
});

describe("Training", () => {
  it("starts a job and says where it runs", async () => {
    const api = fakeApi();
    show(api);
    await userEvent.click(await screen.findByRole("button", { name: "Start" }));
    expect(api.createJob).toHaveBeenCalledWith({ kind: "train", params: { task: "plate", epochs: 50 } });
    expect(await screen.findByRole("status")).toHaveTextContent("Job j1 started on g2-standard-4 in asia-south1-b.");
  });

  it("shows why a job could not start", async () => {
    const api = fakeApi();
    vi.mocked(api.createJob).mockRejectedValueOnce(new Error("job x is still running"));
    show(api);
    await userEvent.click(await screen.findByRole("button", { name: "Start" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("job x is still running");
  });

  it("explains a refused promotion", async () => {
    const api = fakeApi();
    show(api);
    await userEvent.click(await screen.findByRole("button", { name: "Promote" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Not promoted: no golden metrics"));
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
    expect(screen.getByText(/Training the plate model/)).toBeInTheDocument();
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

  it("tells the person how long a training run is expected to take", async () => {
    show(fakeApi());
    expect(await screen.findByText(/Estimated time: about 23 min/)).toBeInTheDocument(); // 4 min + 50 x 20 s + 2 min
  });

  it("starts a plate reader training job and estimates its time", async () => {
    const api = fakeApi();
    show(api);
    await userEvent.selectOptions(await screen.findByLabelText("Kind"), "train_ocr");
    expect(screen.getByText(/Estimated time: about 12 min/)).toBeInTheDocument(); // 4 min + 120 x 3 s + 2 min
    await userEvent.click(screen.getByRole("button", { name: "Start" }));
    expect(api.createJob).toHaveBeenCalledWith({ kind: "train_ocr", params: { epochs: 120 } });
  });

  it("shows how well a plate reader reads, not a detector score", async () => {
    const api = fakeApi();
    vi.mocked(api.models).mockResolvedValue({
      items: [
        {
          ...candidate, id: "plate_ocr-abc", task: "plate_ocr", status: "candidate",
          ocr: { golden_version: "g", images: 80, exact: 0.74, digits_exact: 0.91, letters_exact: 0.8, char_accuracy: 0.9, by_blur: {}, sure_reads: 0, sure_exact: 0 },
        },
      ],
    });
    show(api);
    expect(await screen.findByText("74% of plates exact (digits 91%, letters 80%)")).toBeInTheDocument();
  });

  it("says in plain words what a finished run did and what each model's status means", async () => {
    const api = fakeApi();
    vi.mocked(api.jobs).mockResolvedValue({
      items: [
        {
          id: "run3", kind: "train", status: "succeeded", params: { task: "plate", epochs: 50 },
          created_at: "2026-12-05T20:51:00Z", started_at: null, finished_at: null, message: "", attempts: 1,
          launched_at: null, progress: null,
          result: { model_id: "plate-new", map50_95: 0.5371, gate: { promote: false, reasons: ["gain too small"] } },
        },
      ],
    });
    vi.mocked(api.models).mockResolvedValue({ items: [{ ...candidate, status: "champion" }] });
    show(api);
    expect(await screen.findByText(/New model plate-new, scored 0.537. Not better than the model in use: gain too small./)).toBeInTheDocument();
    expect(screen.getByText("Train the plate finder")).toBeInTheDocument();
    expect(screen.getByText("In use")).toBeInTheDocument();
    expect(screen.getAllByText("golden set", { selector: "abbr" })[0]).toHaveAttribute("title", expect.stringContaining("never learn from"));
  });

  it("keeps the less common jobs under Advanced", async () => {
    show(fakeApi());
    const kind = await screen.findByLabelText("Kind");
    const advanced = within(kind).getByRole("group", { name: "Advanced" });
    expect(within(advanced).getAllByRole("option")).toHaveLength(4);
  });

  it("says when training starts by itself, or that it does not", async () => {
    const api = fakeApi();
    api.trainingTally = vi.fn(async () => ({ added_today: 0, waiting: 0, corrected: 0, checked_read: 0, front_negatives: 0, front_negatives_needed: 75, exam_images: 0, auto_train_min: 100 }));
    show(api);
    expect(await screen.findByTestId("auto-train")).toHaveTextContent("when 100 checked pictures are waiting, at most once a day");
  });

  it("says training does not start by itself when the rule is off", async () => {
    show(fakeApi());
    expect(await screen.findByTestId("auto-train")).toHaveTextContent("does not start by itself");
  });

  it("warns beside Start that a run takes the waiting checks out of the pool", async () => {
    show(fakeApi());
    expect(await screen.findByTestId("pool-warning")).toHaveTextContent(
      "Up to 9 checked pictures are waiting. Starting a run takes them out of the pool for new golden and exam top-ups.",
    );
  });

  it("shows before the click why a candidate cannot be promoted yet", async () => {
    const api = fakeApi();
    vi.mocked(api.models).mockResolvedValue({
      items: [{ ...candidate, promotion: { promoted: false, reasons: ["mAP50-95 gain +0.0004 is below the required +0.0050"] } }],
    });
    show(api);
    expect(await screen.findByText(/Not yet: mAP50-95 gain \+0.0004 is below the required \+0.0050/)).toBeInTheDocument();
  });

  it("says a candidate that passes the gate can be promoted", async () => {
    const api = fakeApi();
    vi.mocked(api.models).mockResolvedValue({ items: [{ ...candidate, promotion: { promoted: true, reasons: [] } }] });
    show(api);
    expect(await screen.findByText("Ready to promote")).toBeInTheDocument();
  });

  it("only candidates can be promoted", async () => {
    const api = fakeApi();
    vi.mocked(api.models).mockResolvedValue({ items: [{ ...candidate, status: "champion" }] });
    show(api);
    await screen.findByText("plate-abc");
    expect(screen.queryByRole("button", { name: "Promote" })).not.toBeInTheDocument();
  });

  it("opens the job form already set up from the address", async () => {
    show(fakeApi(), "/training?kind=train_ocr");
    expect(await screen.findByLabelText("Kind")).toHaveValue("train_ocr");
  });

  it("keeps the chosen job kind and task in the address and ignores ones it does not know", async () => {
    show(fakeApi(), "/training?kind=bogus&task=bogus");
    const kind = await screen.findByLabelText("Kind");
    expect(kind).toHaveValue("train");
    expect(screen.getByLabelText("Model")).toHaveValue("plate");
    await userEvent.selectOptions(screen.getByLabelText("Model"), "truck_front");
    expect(screen.getByTestId("where")).toHaveTextContent("task=truck_front");
    await userEvent.selectOptions(kind, "tidy");
    expect(screen.getByTestId("where")).toHaveTextContent("kind=tidy");
  });
});
