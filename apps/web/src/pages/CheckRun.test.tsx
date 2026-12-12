import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { reviewImage } from "../reviewFixtures";
import { checkItem, fakeApi, renderAt } from "../test-utils";

const where = () => screen.getByTestId("where").textContent;

const item = (n: number, over = {}) => checkItem({ id: `evt-${n}`, image_id: `img-${n}`, state: "checked", reasons: [], ...over });
const front = (n: number, over = {}) =>
  reviewImage(`img-${n}`, {
    status: "reviewed",
    reviewed_at: `2026-12-10T08:0${n}:00Z`,
    annotations: [
      { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.6, h: 0.7 }, confidence: null, origin: "human" },
      { class_id: 0, box: { cx: 0.5, cy: 0.6, w: 0.2, h: 0.1 }, confidence: null, origin: "human" },
    ],
    plate_text: `100${n}`,
    ...over,
  });

function hub(items = [item(1), item(2), item(3), item(4)], over = {}) {
  const left = [...items];
  const api = fakeApi({
    check: vi.fn(async (query) => {
      const offset = query.offset ?? 0;
      const rows = left.slice(offset, offset + (query.limit ?? 50));
      return { items: rows, total: left.length, counts: { all: left.length, needs_look: 0, checked: left.length, wrong: 0, audit: 0 } };
    }) as never,
    image: vi.fn(async (id: string) => ({ ...front(Number(id.slice(4))), previous_id: null, next_id: null, in_list: true })) as never,
    review: vi.fn(async (id: string, body: { near_enough?: boolean | null }) => {
      const at = left.findIndex((one) => one.image_id === id);
      if (body.near_enough !== null && at >= 0) left.splice(at, 1);
      return front(Number(id.slice(4)), { near_enough: body.near_enough ?? null, reviewed_at: "2026-12-12T10:00:00Z" });
    }) as never,
    ...over,
  });
  return api;
}

describe("answering close or far one picture at a time", () => {
  it("shows the first picture with its plate, and the question", async () => {
    renderAt("/check/run", hub());
    expect(await screen.findByText("Is the vehicle close enough for its plate to be read?")).toBeInTheDocument();
    expect(await screen.findByAltText("The vehicle frame")).toHaveAttribute("src", "https://x/img-1.jpg");
    expect(screen.getByText("1001")).toBeInTheDocument();
    expect(screen.getByTestId("plate-zoom")).toBeInTheDocument();
    expect(screen.getByTestId("run-counts")).toHaveTextContent("about 4 left");
  });

  it("saves only the distance, keeping the boxes and the plate, then shows the next picture", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await userEvent.click(await screen.findByRole("button", { name: /Yes, close enough/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
    const [id, body] = (api.review as ReturnType<typeof vi.fn>).mock.calls[0] as [string, Record<string, unknown>];
    expect(id).toBe("img-1");
    expect(body).toMatchObject({ near_enough: true, plate_text: "1001", expected_reviewed_at: "2026-12-10T08:01:00Z" });
    expect((body.annotations as unknown[]).length).toBe(2);
    expect(await screen.findByText("Saved: close enough.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("1002")).toBeInTheDocument());
    expect(screen.getByTestId("run-counts")).toHaveTextContent("answered now: 1");
  });

  it("saves too far with the No button", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await userEvent.click(await screen.findByRole("button", { name: /No, too far/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("img-1", expect.objectContaining({ near_enough: false })));
    expect(await screen.findByText("Saved: too far.")).toBeInTheDocument();
  });

  it("answers with the keys 1 and 2", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await screen.findByText("1001");
    await userEvent.keyboard("1");
    await screen.findByText("1002");
    await userEvent.keyboard("2");
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(2));
    expect(api.review).toHaveBeenLastCalledWith("img-2", expect.objectContaining({ near_enough: false }));
  });

  it("does not show a reference picture, and says how many it left out", async () => {
    renderAt("/check/run", hub([item(1, { golden: true }), item(2, { exam: true }), item(3)]));
    expect(await screen.findByText("1003")).toBeInTheDocument();
    expect(screen.getByTestId("run-counts")).toHaveTextContent("2 reference pictures not shown");
  });

  it("skips on S, and counts it", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await screen.findByText("1001");
    await userEvent.keyboard("s");
    expect(await screen.findByText("1002")).toBeInTheDocument();
    expect(screen.getByTestId("run-counts")).toHaveTextContent("skipped 1");
    expect(api.review).not.toHaveBeenCalled();
  });

  it("opens the full editor when the boxes are wrong, and moves on", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await userEvent.click(await screen.findByRole("link", { name: /Boxes are wrong/ }));
    expect(where()).toBe("/check?side=gate&open=evt-1");
  });

  it("saves not a front on the spot, keeping nothing of the front", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await userEvent.click(await screen.findByRole("button", { name: /Back of the vehicle/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
    const [id, body] = (api.review as ReturnType<typeof vi.fn>).mock.calls[0] as [string, Record<string, unknown>];
    expect(id).toBe("img-1");
    expect(body).toMatchObject({ not_front_kind: "rear", expected_reviewed_at: "2026-12-10T08:01:00Z", annotations: [] });
    expect(body).not.toHaveProperty("near_enough");
    expect(body).not.toHaveProperty("plate_text");
    expect(await screen.findByText("Saved: back of the vehicle.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("1002")).toBeInTheDocument());
    expect(where()).toBe("/check/run");
  });

  it("saves a side or no vehicle with the keys 4 and 5", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await screen.findByText("1001");
    await userEvent.keyboard("4");
    await screen.findByText("1002");
    await userEvent.keyboard("5");
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(2));
    expect(api.review).toHaveBeenNthCalledWith(1, "img-1", expect.objectContaining({ not_front_kind: "side" }));
    expect(api.review).toHaveBeenNthCalledWith(2, "img-2", expect.objectContaining({ not_front_kind: "no_vehicle" }));
  });

  it("takes a not-a-front answer back with the front's boxes and plate as they were", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await userEvent.click(await screen.findByRole("button", { name: /No vehicle/ }));
    await userEvent.click(await screen.findByRole("button", { name: /Undo/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(2));
    const [, body] = (api.review as ReturnType<typeof vi.fn>).mock.calls[1] as [string, Record<string, unknown>];
    expect(body).toMatchObject({ near_enough: null, plate_text: "1001", expected_reviewed_at: "2026-12-12T10:00:00Z" });
    expect(body).not.toHaveProperty("not_front_kind");
    expect((body.annotations as unknown[]).length).toBe(2);
  });

  it("takes an answer back, saving the picture as it was", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await userEvent.click(await screen.findByRole("button", { name: /Yes, close enough/ }));
    await userEvent.click(await screen.findByRole("button", { name: /Undo/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(2));
    expect(api.review).toHaveBeenLastCalledWith("img-1", expect.objectContaining({ near_enough: null, expected_reviewed_at: "2026-12-12T10:00:00Z" }));
    expect(await screen.findByText("Answer taken back.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("1001")).toBeInTheDocument());
    expect(screen.getByTestId("run-counts")).toHaveTextContent("answered now: 0");
  });

  it("keeps the answer when taking it back fails", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await userEvent.click(await screen.findByRole("button", { name: /Yes, close enough/ }));
    (api.review as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new ApiError(500, "hub down"));
    await userEvent.click(await screen.findByRole("button", { name: /Undo/ }));
    expect(await screen.findByText(/Could not take it back: hub down/)).toBeInTheDocument();
    expect(screen.getByTestId("run-counts")).toHaveTextContent("answered now: 1");
  });

  it("stays on the picture when a save fails, and a second tap tries again", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await screen.findByText("1001");
    (api.review as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new ApiError(500, "hub down"));
    await userEvent.click(screen.getByRole("button", { name: /Yes, close enough/ }));
    expect(await screen.findByText(/Not saved: hub down/)).toBeInTheDocument();
    expect(screen.getByText("1001")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Yes, close enough/ }));
    expect(await screen.findByText("Saved: close enough.")).toBeInTheDocument();
  });

  it("skips a picture someone else changed (409), with the reason", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await screen.findByText("1001");
    (api.review as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new ApiError(409, "changed elsewhere"));
    await userEvent.click(screen.getByRole("button", { name: /Yes, close enough/ }));
    expect(await screen.findByText(/Skipped, it cannot be answered here: changed elsewhere/)).toBeInTheDocument();
    expect(await screen.findByText("1002")).toBeInTheDocument();
    expect(screen.getByTestId("run-counts")).toHaveTextContent("answered now: 0");
  });

  it("skips a picture the hub will not take in its old state (422)", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await screen.findByText("1001");
    (api.review as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new ApiError(422, "no plate"));
    await userEvent.click(screen.getByRole("button", { name: /No, too far/ }));
    expect(await screen.findByText(/no plate/)).toBeInTheDocument();
    expect(await screen.findByText("1002")).toBeInTheDocument();
  });

  it("moves on from a picture that is gone (404)", async () => {
    const api = hub(undefined, {
      image: vi.fn(async (id: string) => {
        if (id === "img-1") throw new ApiError(404, "unknown image");
        return { ...front(Number(id.slice(4))), previous_id: null, next_id: null, in_list: true };
      }),
    });
    renderAt("/check/run", api);
    expect(await screen.findByText("1002")).toBeInTheDocument();
    expect(screen.getByText("That picture is not here any more. Moved on.")).toBeInTheDocument();
  });

  it("says so when the picture did not load, and tries again on request", async () => {
    const image = vi.fn(async (id: string) => ({ ...front(Number(id.slice(4))), previous_id: null, next_id: null, in_list: true }));
    image.mockRejectedValueOnce(new ApiError(500, "storage down"));
    renderAt("/check/run", hub(undefined, { image }));
    expect(await screen.findByText(/The picture did not load: storage down/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("1001")).toBeInTheDocument();
  });

  it("will not save while the picture is still loading", async () => {
    const api = hub(undefined, { image: vi.fn(() => new Promise(() => undefined)) });
    renderAt("/check/run", api);
    expect(await screen.findByRole("button", { name: /Yes, close enough/ })).toBeDisabled();
    await userEvent.keyboard("1");
    expect(api.review).not.toHaveBeenCalled();
  });

  it("says all is done when nothing is waiting", async () => {
    renderAt("/check/run", hub([]));
    expect(await screen.findByText("All done. Nothing is waiting here.")).toBeInTheDocument();
  });

  it("says all is done after the last answer", async () => {
    renderAt("/check/run", hub([item(1)]));
    await userEvent.click(await screen.findByRole("button", { name: /Yes, close enough/ }));
    expect(await screen.findByText("All done. Nothing is waiting here.")).toBeInTheDocument();
  });

  it("offers a retry when the list cannot be read", async () => {
    const check = vi.fn(async () => ({ items: [item(1)], total: 1, counts: { all: 1, needs_look: 0, checked: 1, wrong: 0, audit: 0 } }));
    check.mockRejectedValueOnce(new ApiError(500, "list down"));
    renderAt("/check/run", hub(undefined, { check }));
    expect(await screen.findByText(/Could not read the list: list down/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("1001")).toBeInTheDocument();
  });

  it("reads ahead: the next pictures are asked for before they are needed", async () => {
    const api = hub();
    renderAt("/check/run", api);
    await screen.findByText("1001");
    await waitFor(() => expect(api.image).toHaveBeenCalledWith("img-3"));
  });

  it("uses plain words, with no raw class names", async () => {
    const { container } = renderAt("/check/run", hub());
    await screen.findByText("1001");
    expect(container.textContent).not.toMatch(/truck_front|rear_side|champion|mAP/);
  });
});
