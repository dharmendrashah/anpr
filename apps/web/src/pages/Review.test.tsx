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
  proposals: [{ class_id: 0, box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.1 }, confidence: 0.6, origin: "ai" }],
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
    expect(screen.getAllByTestId("box")).toHaveLength(1);
    expect(screen.getByText("2 images in this queue")).toBeInTheDocument();
  });

  it("accepting saves the boxes and moves to the next image", async () => {
    const api = fakeApi([image("a"), image("b")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Accept/ }));
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg"));
    expect(api.review).toHaveBeenCalledWith("a", {
      annotations: [{ class_id: 0, box: { cx: 0.5, cy: 0.5, w: 0.2, h: 0.1 } }],
    });
    expect(screen.getByText("1 images in this queue")).toBeInTheDocument();
  });

  it("marking an image unusable sends no boxes", async () => {
    const api = fakeApi([image("a"), image("b")]);
    show(api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Unusable/ }));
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
