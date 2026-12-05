import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { ModelRecord } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { buildJob, Training } from "./Training";

const candidate: ModelRecord = {
  id: "plate-abc",
  task: "plate",
  parent_id: null,
  dataset_version: "d1",
  weights_uri: "gs://b/w.pt",
  created_at: "2026-12-04T00:00:00Z",
  status: "candidate",
  metrics: null,
};

function fakeApi(): Api {
  return {
    jobs: vi.fn(async () => ({ items: [] })),
    models: vi.fn(async () => ({ items: [candidate] })),
    createJob: vi.fn(async () => ({ job: { id: "j1" }, worker: "g2-standard-4 in asia-south1-b" })),
    promote: vi.fn(async () => ({ promoted: false, reasons: ["no golden metrics"] })),
  } as unknown as Api;
}

const show = (api: Api) =>
  render(
    <ApiContext.Provider value={api}>
      <Training />
    </ApiContext.Provider>,
  );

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

  it("only candidates can be promoted", async () => {
    const api = fakeApi();
    vi.mocked(api.models).mockResolvedValue({ items: [{ ...candidate, status: "champion" }] });
    show(api);
    await screen.findByText("plate-abc");
    expect(screen.queryByRole("button", { name: "Promote" })).not.toBeInTheDocument();
  });
});
