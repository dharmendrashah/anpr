import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { ImageView } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { renderAt } from "../test-utils";
import { clearCaches } from "../lib/cache";

const image = (id: string, over: Partial<ImageView> = {}): ImageView => ({
  id,
  uri: `gs://b/${id}.jpg`,
  background: false,
  backend_digits: null,
  event_id: null,
  captured_at: null,
  near_enough: null,
  not_front_kind: null,
  front_area: null,
  settings_version: null,
  exam: false,
  backend_plate: null,
  url: `https://x/${id}.jpg`,
  width: 100,
  height: 50,
  device: "wb1",
  group: id,
  status: "proposed",
  proposals: [
    { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.6, h: 0.7 }, confidence: 0.9, origin: "ai" },
    { class_id: 0, box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.1 }, confidence: 0.6, origin: "ai" },
  ],
  annotations: [],
  audit_pending: false,
  golden: false,
  reviewed_at: null,
  plate_text: null,
  plate_unreadable: false,
  suggested_plate: "1871",
  ...over,
});

function fakeApi(items: ImageView[]): Api {
  return {
    images: vi.fn(async () => ({ total: items.length, items })),
    imageCounts: vi.fn(async () => ({ queues: { proposed: items.length }, devices: ["wb1"] })),
    image: vi.fn(async (id: string) => ({ ...(items.find((i) => i.id === id) ?? image(id)), previous_id: null, next_id: null, in_list: true })),
    review: vi.fn(async (id: string, body: { annotations: unknown[] }) =>
      image(id, {
        status: "reviewed",
        annotations: body.annotations as ImageView["annotations"],
      }),
    ),
    setGolden: vi.fn(async (id: string, golden: boolean) => image(id, { status: "reviewed", golden })),
    reopen: vi.fn(async (id: string) => image(id)),
  } as unknown as Api;
}

function show(api: Api, url = "/review?open=a") {
  return renderAt(url, api);
}

describe("Review", () => {
  beforeEach(() => {
    sessionStorage.clear();
    clearCaches();
  });

  it("shows the first image of the queue with the AI's box", async () => {
    show(fakeApi([image("a"), image("b")]));
    expect(await screen.findByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg");
    expect(screen.getAllByTestId("box")).toHaveLength(2);
  });

  it("accepting saves the boxes and moves to the next image", async () => {
    const api = fakeApi([image("a"), image("b")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg"));
    expect(api.review).toHaveBeenCalledWith("a", {
      annotations: [
        { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.6, h: 0.7 } },
        { class_id: 0, box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.1 } },
      ],
      plate_text: "1871",
      expected_reviewed_at: null,
    });
  });

  it("marking an image unusable sends no boxes", async () => {
    const api = fakeApi([image("a"), image("b")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Reject/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("a", { annotations: [], unusable: true, expected_reviewed_at: null }));
  });

  it("Enter accepts from the keyboard", async () => {
    const api = fakeApi([image("a"), image("b")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    fireEvent.keyDown(window, { key: "Enter" });
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
  });

  it("skipping moves the image to the back without saving", async () => {
    const api = fakeApi([image("a"), image("b")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Skip/ }));
    expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg");
    expect(api.review).not.toHaveBeenCalled();
  });

  it("shows the server's message when saving fails and keeps the image", async () => {
    const api = fakeApi([image("a")]);
    vi.mocked(api.review).mockRejectedValueOnce(new Error("boom"));
    show(api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg");
  });

  it("flags the wrong boxes in red and removes them with one tap before saving", async () => {
    const box = (class_id: number, cx: number, cy: number, w: number, h: number, confidence: number) => ({
      class_id, box: { cx, cy, w, h }, confidence, origin: "ai" as const,
    });
    const api = fakeApi([
      image("a", {
        proposals: [
          box(1, 0.48, 0.2, 0.35, 0.4, 0.94), // truck front
          box(0, 0.54, 0.35, 0.08, 0.05, 0.92), // the real plate
          box(0, 0.75, 0.37, 0.06, 0.05, 0.25), // kerb mark
          box(0, 0.93, 0.45, 0.05, 0.04, 0.3), // kerb mark
        ],
      }),
    ]);
    show(api);
    await screen.findByAltText("vehicle frame");
    expect(screen.getAllByTestId("box-label")).toHaveLength(4);
    await userEvent.click(screen.getByRole("button", { name: /Remove 2 doubtful boxes/ }));
    expect(screen.getAllByTestId("box")).toHaveLength(2);
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
    const sent = vi.mocked(api.review).mock.calls[0]?.[1];
    expect(sent?.annotations.map((a) => a.class_id)).toEqual([1, 0]);
  });

  it("offers no removal when every box looks right", async () => {
    show(fakeApi([image("a", { proposals: [
      { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.6, h: 0.7 }, confidence: 0.95, origin: "ai" },
      { class_id: 0, box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.1 }, confidence: 0.95, origin: "ai" },
    ] })]));
    await screen.findByAltText("vehicle frame");
    expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
  });

  it("will not accept an image until the vehicle front is marked, but can always reject it", async () => {
    const api = fakeApi([
      image("a", {
        proposals: [{ class_id: 0, box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.1 }, confidence: 0.9, origin: "ai" }],
      }),
    ]);
    show(api);
    await screen.findByAltText("vehicle frame");
    expect(screen.getByRole("alert")).toHaveTextContent("No vehicle front on this image.");
    expect(screen.getByRole("button", { name: /Accept/ })).toBeDisabled();
    fireEvent.keyDown(window, { key: "Enter" });
    expect(api.review).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /Reject/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("a", { annotations: [], unusable: true, expected_reviewed_at: null }));
  });

  it("with two vehicles marked it asks for the nearest only, and one tap removes the far one", async () => {
    const api = fakeApi([
      image("a", {
        proposals: [
          { class_id: 1, box: { cx: 0.7, cy: 0.37, w: 0.25, h: 0.47 }, confidence: 0.96, origin: "ai" },
          { class_id: 1, box: { cx: 0.29, cy: 0.4, w: 0.06, h: 0.14 }, confidence: 0.88, origin: "ai" },
          { class_id: 0, box: { cx: 0.7, cy: 0.55, w: 0.07, h: 0.04 }, confidence: 0.78, origin: "ai" },
        ],
      }),
    ]);
    show(api);
    await screen.findByAltText("vehicle frame");
    expect(screen.getByRole("button", { name: /Accept/ })).toBeDisabled(); // two fronts marked
    await userEvent.click(screen.getByRole("button", { name: /Remove 1 doubtful box/ }));
    expect(screen.getAllByTestId("box")).toHaveLength(2);
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
    const sent = vi.mocked(api.review).mock.calls[0]?.[1];
    expect(sent?.annotations.filter((a) => a.class_id === 1)).toHaveLength(1);
  });

  it("a rejected image can be restored once the front is drawn in", async () => {
    const api = fakeApi([image("a", { status: "unusable" })]);
    show(api, "/review?queue=unusable&open=a");
    await waitFor(() => expect(api.images).toHaveBeenLastCalledWith({ status: "unusable", limit: 25, offset: 0 }));
    expect(await screen.findByRole("button", { name: /Restore/ })).toBeEnabled();
  });

  it("lets you step back to the image you just accepted and fix it", async () => {
    const api = fakeApi([image("a"), image("b")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    expect(screen.queryByRole("button", { name: /Back/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg"));

    await userEvent.click(screen.getByRole("button", { name: /Back/ }));
    expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg");
    expect(screen.getAllByTestId("box")).toHaveLength(2); // what was saved, ready to edit

    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.review).mock.calls[1]?.[0]).toBe("a"); // saved again, not duplicated
  });

  it("Back also works from the keyboard and goes further back one decision at a time", async () => {
    const api = fakeApi([image("a"), image("b"), image("c")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg"));
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/c.jpg"));
    fireEvent.keyDown(window, { key: "b" });
    expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg");
    fireEvent.keyDown(window, { key: "b" });
    expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg");
    expect(screen.queryByRole("button", { name: /Back/ })).not.toBeInTheDocument();
  });

  it("sends a wrongly accepted image back to the review queue", async () => {
    const api = fakeApi([image("a", { status: "reviewed", reviewed_at: "2026-12-05T10:00:00Z" }), image("b", { status: "reviewed" })]);
    show(api, "/review?queue=reviewed&open=a");
    await userEvent.click(await screen.findByRole("button", { name: /Send back to review/ }));
    expect(api.reopen).toHaveBeenCalledWith("a");
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg"));
  });

  it("offers no send-back for an image that is already waiting for review", async () => {
    show(fakeApi([image("a")]));
    await screen.findByAltText("vehicle frame");
    expect(screen.queryByRole("button", { name: /Send back to review/ })).not.toBeInTheDocument();
  });

  it("prefills the plate number from the device's read and shows the plate enlarged", async () => {
    show(fakeApi([image("a", { suggested_plate: "1568MH" })]));
    await screen.findByAltText("vehicle frame");
    expect(screen.getByLabelText("Plate number")).toHaveValue("1568MH");
    expect(screen.getByTestId("plate-zoom")).toBeInTheDocument();
    expect(screen.getByText(/Prefilled from the device's read/)).toBeInTheDocument();
  });

  it("saves the number the person typed, tidied", async () => {
    const api = fakeApi([image("a", { suggested_plate: "1568MH" }), image("b")]);
    show(api);
    const field = await screen.findByLabelText("Plate number");
    await userEvent.clear(field);
    await userEvent.type(field, "283 th");
    expect(field).toHaveValue("283 TH");
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
    expect(vi.mocked(api.review).mock.calls[0]?.[1].plate_text).toBe("283TH");
  });

  it("will not accept without a plate number, until it is typed or ticked unreadable", async () => {
    const api = fakeApi([image("a", { suggested_plate: null })]);
    show(api);
    const field = await screen.findByLabelText("Plate number");
    const accept = screen.getByRole("button", { name: /Accept/ });
    expect(accept).toBeDisabled();
    await userEvent.type(field, "ABC");
    expect(accept).toBeDisabled(); // letters first is not a plate
    await userEvent.clear(field);
    await userEvent.type(field, "4471");
    expect(accept).toBeEnabled();
    await userEvent.clear(field);
    expect(accept).toBeDisabled();
    await userEvent.click(screen.getByLabelText(/Cannot be read/));
    expect(accept).toBeEnabled();
    await userEvent.click(accept);
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
    const sent = vi.mocked(api.review).mock.calls[0]?.[1];
    expect(sent?.plate_unreadable).toBe(true);
    expect(sent?.plate_text).toBeUndefined();
  });

  it("Enter in the plate field accepts, so a prefilled plate takes one key press", async () => {
    const api = fakeApi([image("a"), image("b")]);
    show(api);
    const field = await screen.findByLabelText("Plate number");
    await userEvent.type(field, "{Enter}");
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
  });

  it("an image keeps the plate number saved on it, ahead of the device's read", async () => {
    show(fakeApi([image("a", { status: "reviewed", plate_text: "8392YR", suggested_plate: "8392" })]));
    expect(await screen.findByLabelText("Plate number")).toHaveValue("8392YR");
    expect(screen.queryByText(/Prefilled from the device/)).not.toBeInTheDocument();
  });

  it("a rejected image needs no plate number", async () => {
    const api = fakeApi([image("a", { suggested_plate: null })]);
    show(api);
    await screen.findByLabelText("Plate number");
    await userEvent.click(screen.getByRole("button", { name: /Reject/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("a", { annotations: [], unusable: true, expected_reviewed_at: null }));
  });

  it("says so when the queue is empty", async () => {
    show(fakeApi([]));
    expect(await screen.findByText("Nothing in this list.")).toBeInTheDocument();
  });

  it("reviewed images can join the golden set", async () => {
    const api = fakeApi([image("a", { status: "reviewed" })]);
    show(api);
    await userEvent.click(await screen.findByRole("button", { name: /Add to golden set/ }));
    expect(api.setGolden).toHaveBeenCalledWith("a", true);
    expect(await screen.findByRole("button", { name: /Remove from golden set/ })).toBeInTheDocument();
  });

  it("reloads the list when the person picks another queue", async () => {
    const api = fakeApi([image("a")]);
    show(api, "/review");
    await screen.findByTestId("image-row");
    await userEvent.click(screen.getByRole("tab", { name: /AI audit/ }));
    await waitFor(() => expect(api.images).toHaveBeenLastCalledWith({ status: "audit", limit: 25, offset: 0 }));
  });

  it("opens the queue named in the address and asks the hub for it", async () => {
    const api = fakeApi([image("a")]);
    show(api, "/review?queue=reviewed&open=a");
    await screen.findByAltText("vehicle frame");
    expect(api.images).toHaveBeenCalledWith(expect.objectContaining({ status: "reviewed" }));
  });

  it("puts the chosen queue in the address, and ignores a queue it does not know", async () => {
    const api = fakeApi([image("a")]);
    show(api, "/review?queue=nonsense");
    await screen.findByTestId("image-row");
    expect(api.images).toHaveBeenCalledWith(expect.objectContaining({ status: "proposed" }));
    await userEvent.click(screen.getByRole("tab", { name: /AI audit/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/review?queue=audit");
  });

  it("keeps what was typed on one image while another is shown, and not on the other", async () => {
    show(fakeApi([image("a"), image("b")]));
    const field = await screen.findByLabelText("Plate number");
    await userEvent.clear(field);
    await userEvent.type(field, "999");
    vi.spyOn(window, "confirm").mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg"));
    expect(screen.getByLabelText("Plate number")).toHaveValue("1871");
    await userEvent.click(screen.getByRole("button", { name: /Previous/ }));
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg"));
    expect(screen.getByLabelText("Plate number")).toHaveValue("999");
  });

  describe("pace stopwatch", () => {
    const load = () => fireEvent.load(screen.getByAltText("vehicle frame"));

    it("counts images saved after their picture loaded, and shows too few under five", async () => {
      show(fakeApi([image("p1"), image("p2")]), "/review?open=p1");
      await screen.findByAltText("vehicle frame");
      load();
      await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
      await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/p2.jpg"));
      expect(screen.getByTestId("pace")).toHaveTextContent("1 saved");
      expect(screen.getByTestId("pace")).toHaveTextContent("too few images yet");
    });

    it("shows the median and quartiles from five images, and Reset clears them", async () => {
      show(fakeApi(["q1", "q2", "q3", "q4", "q5", "q6"].map((id) => image(id))), "/review?open=q1");
      for (let i = 0; i < 5; i += 1) {
        await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", `https://x/q${i + 1}.jpg`));
        load();
        await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
      }
      await waitFor(() => expect(screen.getByTestId("pace")).toHaveTextContent("typing median"));
      expect(screen.getByTestId("pace")).toHaveTextContent("5 saved");
      await userEvent.click(screen.getByRole("button", { name: "Reset" }));
      expect(screen.getByTestId("pace")).toHaveTextContent("0 saved");
    });

    it("does not count a reject, a skip or an exam image", async () => {
      show(fakeApi([image("r1"), image("r2"), image("r3", { exam: true }), image("r4")]), "/review?open=r1");
      await screen.findByAltText("vehicle frame");
      load();
      await userEvent.click(screen.getByRole("button", { name: /Reject/ }));
      await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/r2.jpg"));
      load();
      await userEvent.click(screen.getByRole("button", { name: /Skip/ }));
      await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/r3.jpg"));
      load();
      await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
      await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/r4.jpg"));
      expect(screen.getByTestId("pace")).toHaveTextContent("0 saved");
    });

    it("counts nothing when the save fails", async () => {
      const api = fakeApi([image("f1")]);
      vi.mocked(api.review).mockRejectedValueOnce(new Error("boom"));
      show(api, "/review?open=f1");
      await screen.findByAltText("vehicle frame");
      load();
      await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
      await screen.findByRole("alert");
      expect(screen.getByTestId("pace")).toHaveTextContent("0 saved");
    });
  });
});
