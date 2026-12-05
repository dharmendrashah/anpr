import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import type { ImageView } from "../api/types.gen";
import { ApiContext } from "../ApiContext";
import { Review } from "./Review";

const image = (id: string, over: Partial<ImageView> = {}): ImageView => ({
  id,
  uri: `gs://b/${id}.jpg`,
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
  ...over,
});

function fakeApi(items: ImageView[]): Api {
  return {
    images: vi.fn(async () => ({ total: items.length, items })),
    review: vi.fn(async (id: string) => image(id, { status: "reviewed" })),
    setGolden: vi.fn(async (id: string, golden: boolean) => image(id, { status: "reviewed", golden })),
  } as unknown as Api;
}

function show(api: Api) {
  return render(
    <ApiContext.Provider value={api}>
      <Review />
    </ApiContext.Provider>,
  );
}

describe("Review", () => {
  it("shows the first image of the queue with the AI's box", async () => {
    show(fakeApi([image("a"), image("b")]));
    expect(await screen.findByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg");
    expect(screen.getAllByTestId("box")).toHaveLength(2);
    expect(screen.getByText("2 images in this queue")).toBeInTheDocument();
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
    });
    expect(screen.getByText("1 images in this queue")).toBeInTheDocument();
  });

  it("marking an image unusable sends no boxes", async () => {
    const api = fakeApi([image("a"), image("b")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Reject/ }));
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("a", { annotations: [], unusable: true }));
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
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("a", { annotations: [], unusable: true }));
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
    show(api);
    await userEvent.selectOptions(await screen.findByLabelText("Queue"), "unusable");
    await waitFor(() => expect(api.images).toHaveBeenLastCalledWith({ status: "unusable", limit: 20 }));
    expect(await screen.findByRole("button", { name: /Restore/ })).toBeEnabled();
  });

  it("says so when the queue is empty", async () => {
    show(fakeApi([]));
    expect(await screen.findByText("Nothing in this queue.")).toBeInTheDocument();
  });

  it("reviewed images can join the golden set", async () => {
    const api = fakeApi([image("a", { status: "reviewed" })]);
    show(api);
    await userEvent.click(await screen.findByRole("button", { name: /Add to golden set/ }));
    expect(api.setGolden).toHaveBeenCalledWith("a", true);
    expect(await screen.findByRole("button", { name: /Remove from golden set/ })).toBeInTheDocument();
  });

  it("reloads the queue when the person picks another one", async () => {
    const api = fakeApi([image("a")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    await userEvent.selectOptions(screen.getByLabelText("Queue"), "audit");
    await waitFor(() => expect(api.images).toHaveBeenLastCalledWith({ status: "audit", limit: 20 }));
  });
});
