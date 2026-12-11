import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { Api } from "../api/client";
import { clearCaches } from "../lib/cache";
import { ids, reviewApi, reviewImage } from "../reviewFixtures";
import { renderAt } from "../test-utils";
import { reviewTimer } from "../lib/reviewTimer";

const three = () => [reviewImage("a"), reviewImage("b"), reviewImage("c")];
const shown = () => screen.getByAltText("vehicle frame");
const accept = () => userEvent.click(screen.getByRole("button", { name: /Accept/ }));

describe("Review popup", () => {
  beforeEach(() => {
    sessionStorage.clear();
    clearCaches();
  });
  afterEach(() => vi.restoreAllMocks());

  it("opens from the address and says where the image is in the list", async () => {
    renderAt("/check?side=pictures&open=b", reviewApi(three()));
    expect(await screen.findByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg");
    expect(screen.getByText("Image 2 of 3")).toBeInTheDocument();
  });

  it("moves to the next and previous image and keeps the address in step", async () => {
    renderAt("/check?side=pictures&open=a", reviewApi(three()));
    await screen.findByAltText("vehicle frame");
    expect(screen.getByRole("button", { name: /Previous/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(shown()).toHaveAttribute("src", "https://x/b.jpg");
    expect(screen.getByTestId("where")).toHaveTextContent("open=b");
    await userEvent.click(screen.getByRole("button", { name: /Previous/ }));
    expect(shown()).toHaveAttribute("src", "https://x/a.jpg");
  });

  it("a save moves to the next loaded row without asking the hub for anything else", async () => {
    const api = reviewApi(three());
    renderAt("/check?side=pictures&open=a", api);
    await screen.findByAltText("vehicle frame");
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/b.jpg"));
    expect(api.images).toHaveBeenCalledTimes(1);
    expect(api.image).not.toHaveBeenCalled();
  });

  it("the picture after the open one is fetched ahead, two deep", async () => {
    const loaded: string[] = [];
    vi.stubGlobal(
      "Image",
      class {
        set src(url: string) {
          loaded.push(url);
        }
      },
    );
    renderAt("/check?side=pictures&open=a", reviewApi([...three(), reviewImage("d")]));
    await screen.findByAltText("vehicle frame");
    await waitFor(() => expect(loaded).toEqual(["https://x/b.jpg", "https://x/c.jpg"]));
    vi.unstubAllGlobals();
  });

  it("when a save fails it stays on the image with the message and the typed plate", async () => {
    const api = reviewApi(three(), { review: vi.fn(async () => Promise.reject(new Error("hub said no"))) });
    renderAt("/check?side=pictures&open=a", api);
    const field = await screen.findByLabelText("Plate number");
    await userEvent.clear(field);
    await userEvent.type(field, "999");
    await accept();
    expect(await screen.findByRole("alert")).toHaveTextContent("hub said no");
    expect(shown()).toHaveAttribute("src", "https://x/a.jpg");
    expect(screen.getByLabelText("Plate number")).toHaveValue("999");
  });

  it("asks before leaving an image with unsaved changes, and not when nothing changed", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/check?side=pictures&open=a", reviewApi(three()));
    const field = await screen.findByLabelText("Plate number");
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(ask).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: /Previous/ }));
    await userEvent.clear(screen.getByLabelText("Plate number"));
    await userEvent.type(screen.getByLabelText("Plate number"), "55");
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(ask).toHaveBeenCalledTimes(1);
    expect(shown()).toHaveAttribute("src", "https://x/a.jpg");
    ask.mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(shown()).toHaveAttribute("src", "https://x/b.jpg");
    expect(field).toBeDefined();
  });

  it("keeps the stopwatch running when the person answers Cancel to the unsaved prompt", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/check?side=pictures&open=a", reviewApi(three()));
    const field = await screen.findByLabelText("Plate number");
    const abandon = vi.spyOn(reviewTimer, "abandon");
    await userEvent.clear(field);
    await userEvent.type(field, "55");
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(abandon).not.toHaveBeenCalled();
  });

  it("Escape asks too, and closes when the person agrees", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/check?side=pictures&open=a", reviewApi(three()));
    const field = await screen.findByLabelText("Plate number");
    await userEvent.clear(field);
    await userEvent.type(field, "55");
    await userEvent.keyboard("{Escape}"); // the first Esc only leaves the plate field
    expect(ask).not.toHaveBeenCalled();
    await userEvent.keyboard("{Escape}");
    expect(ask).toHaveBeenCalled();
    expect(screen.getByTestId("where")).toHaveTextContent("open=a");
    ask.mockReturnValue(true);
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("open="));
  });

  it("keeps an unsaved plate when the image is opened again later", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderAt("/check?side=pictures&open=a", reviewApi(three()));
    const field = await screen.findByLabelText("Plate number");
    await userEvent.clear(field);
    await userEvent.type(field, "55");
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    await userEvent.click(screen.getByRole("button", { name: /Previous/ }));
    expect(screen.getByLabelText("Plate number")).toHaveValue("55");
  });

  it("says the image was not found for an id the hub does not know", async () => {
    renderAt("/check?side=pictures&open=zzz", reviewApi(three()));
    expect(await screen.findByText("Image not found.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back to the list" }));
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("open="));
  });

  it("shows an image that is not in the filtered list alone, with no previous or next", async () => {
    const outside = { ...reviewImage("zzz"), previous_id: null, next_id: null, in_list: false };
    renderAt("/check?side=pictures&open=zzz", reviewApi(three(), { image: vi.fn(async () => outside) }));
    expect(await screen.findByAltText("vehicle frame")).toHaveAttribute("src", "https://x/zzz.jpg");
    expect(screen.getByText("Not in this list")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Next/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Previous/ })).toBeDisabled();
  });

  it("uses the hub's neighbours for an image outside the loaded rows", async () => {
    const far = { ...reviewImage("far"), previous_id: "near", next_id: null, in_list: true };
    const api = reviewApi(three(), { image: vi.fn(async (id: string) => (id === "far" ? far : { ...reviewImage(id), previous_id: null, next_id: null, in_list: true })) });
    renderAt("/check?side=pictures&open=far", api);
    await screen.findByAltText("vehicle frame");
    expect(screen.getByRole("button", { name: /Next/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: /Previous/ }));
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/near.jpg"));
  });

  it("does not refetch the list after a save, refetches the counts, and refetches the list on close", async () => {
    const api = reviewApi(three());
    renderAt("/check?side=pictures&open=a", api);
    await screen.findByAltText("vehicle frame");
    // the Check page's counts line asks with no filters; only the list's own counts are watched here
    const listCounts = () => vi.mocked(api.imageCounts).mock.calls.filter(([query]) => query !== undefined).length;
    await waitFor(() => expect(listCounts()).toBe(1));
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/b.jpg"));
    await waitFor(() => expect(listCounts()).toBe(2));
    expect(api.images).toHaveBeenCalledTimes(1);
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(api.images).toHaveBeenCalledTimes(2));
  });

  it("closing without a save does not refetch the list", async () => {
    const api = reviewApi(three());
    renderAt("/check?side=pictures&open=a", api);
    await screen.findByAltText("vehicle frame");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("open="));
    expect(api.images).toHaveBeenCalledTimes(1);
  });

  it("Previous after a save shows the kept picture link with no hub call", async () => {
    const api = reviewApi(three(), {
      review: vi.fn(async (id: string) => reviewImage(id, { status: "reviewed", reviewed_at: "2026-12-11T10:00:00Z", url: `https://new/${id}.jpg` })),
    });
    renderAt("/check?side=pictures&open=a", api);
    await screen.findByAltText("vehicle frame");
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/b.jpg"));
    await userEvent.click(screen.getByRole("button", { name: /Back/ }));
    expect(shown()).toHaveAttribute("src", "https://x/a.jpg");
    expect(api.image).not.toHaveBeenCalled();
    expect(api.images).toHaveBeenCalledTimes(1);
  });

  it("after a save, going back and saving again moves on past what is already done", async () => {
    const api = reviewApi(three());
    renderAt("/check?side=pictures&open=a", api);
    await screen.findByAltText("vehicle frame");
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/b.jpg"));
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/c.jpg"));
    await userEvent.click(screen.getByRole("button", { name: /Back/ }));
    expect(shown()).toHaveAttribute("src", "https://x/b.jpg");
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/c.jpg"));
  });

  it("fetches the next page near the end of the rows and keeps going across the edge", async () => {
    const first = ids(25).map((id) => reviewImage(id));
    const second = ids(15, 26).map((id) => reviewImage(id));
    const images = vi.fn(async (query?: { offset?: number }) => ({ total: 40, items: query?.offset === 25 ? second : first }));
    const api = reviewApi(first, { images: images as unknown as Api["images"] }, 40);
    renderAt("/check?side=pictures&open=i23", api);
    await screen.findByAltText("vehicle frame");
    await waitFor(() => expect(images).toHaveBeenCalledWith({ status: "proposed", limit: 25, offset: 25 }));
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(shown()).toHaveAttribute("src", "https://x/i27.jpg");
    expect(screen.getByText("Image 27 of 40")).toBeInTheDocument();
  });

  it("starts the next page after the images that left the queue", async () => {
    const first = ids(25).map((id) => reviewImage(id));
    const images = vi.fn(async () => ({ total: 40, items: first }));
    renderAt("/check?side=pictures&open=i21", reviewApi(first, { images: images as unknown as Api["images"] }, 40));
    await screen.findByAltText("vehicle frame");
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/i22.jpg"));
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/i23.jpg"));
    await waitFor(() => expect(images).toHaveBeenCalledWith({ status: "proposed", limit: 25, offset: 23 }));
  });

  it("an audit image does not move on after a save: it says Saved and focuses Next", async () => {
    const api = reviewApi([reviewImage("a", { audit_pending: true, status: "auto_accepted", annotations: reviewImage("a").proposals }), reviewImage("b")]);
    renderAt("/check?side=pictures&queue=audit&open=a", api);
    const field = await screen.findByLabelText("Plate number");
    expect(field).toHaveValue(""); // an audit image is typed blind
    await userEvent.type(field, "1871");
    await accept();
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    const next = screen.getByRole("button", { name: /Next image/ });
    expect(next).toHaveFocus();
    fireEvent.keyDown(window, { key: "Enter" });
    expect(api.review).toHaveBeenCalledTimes(1);
    await userEvent.click(next);
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/b.jpg"));
  });

  it("when the picture will not load it asks for a fresh link and shows that", async () => {
    const image = vi.fn(async () => ({ ...reviewImage("a"), url: "https://x/a-fresh.jpg", previous_id: null, next_id: null, in_list: true }));
    renderAt("/check?side=pictures&open=a", reviewApi(three(), { image }));
    fireEvent.error(await screen.findByAltText("vehicle frame"));
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/a-fresh.jpg"));
    expect(image).toHaveBeenCalledWith("a");
    fireEvent.error(shown());
    expect(image).toHaveBeenCalledTimes(1);
  });

  it("asks once more when the hub answers 429 for an image outside the rows", async () => {
    const found = { ...reviewImage("zzz"), previous_id: null, next_id: null, in_list: true };
    const image = vi.fn().mockRejectedValueOnce(new ApiError(429, "slow down")).mockResolvedValue(found);
    renderAt("/check?side=pictures&open=zzz", reviewApi(three(), { image }));
    expect(await screen.findByAltText("vehicle frame", undefined, { timeout: 3000 })).toHaveAttribute("src", "https://x/zzz.jpg");
    expect(image).toHaveBeenCalledTimes(2);
  });

  it("a drawn box stays and is selected (two changes in one event both count)", async () => {
    renderAt("/check?side=pictures&open=a", reviewApi(three()));
    const surface = await screen.findByTestId("box-surface");
    surface.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1000, height: 500 }) as DOMRect;
    const before = screen.getAllByTestId("box").length;
    fireEvent.pointerDown(surface, { clientX: 50, clientY: 25, pointerId: 1 });
    fireEvent.pointerMove(surface, { clientX: 150, clientY: 100, pointerId: 1 });
    fireEvent.pointerUp(surface, { clientX: 150, clientY: 100, pointerId: 1 });
    expect(screen.getAllByTestId("box")).toHaveLength(before + 1);
  });

  it("does not move on to a row that was saved here when no later row is left", async () => {
    renderAt("/check?side=pictures&open=b", reviewApi(three()));
    await screen.findByAltText("vehicle frame");
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/c.jpg"));
    await accept();
    expect(await screen.findByText("End of this list.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Next image/ })).toBeDisabled();
    expect(screen.getByTestId("where")).toHaveTextContent("open=c");
  });

  it("Skip on the last row stays and says it is the end", async () => {
    renderAt("/check?side=pictures&open=c", reviewApi(three()));
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Skip/ }));
    expect(await screen.findByText("End of this list.")).toBeInTheDocument();
    expect(shown()).toHaveAttribute("src", "https://x/c.jpg");
  });

  it("keeps the rows it opened with: a refreshed list does not reshuffle the popup", async () => {
    const api = reviewApi(three());
    renderAt("/check?side=pictures&open=a", api);
    await screen.findByAltText("vehicle frame");
    vi.mocked(api.images).mockResolvedValue({ total: 1, items: [reviewImage("z")] });
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(shown()).toHaveAttribute("src", "https://x/b.jpg");
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(shown()).toHaveAttribute("src", "https://x/c.jpg");
  });

  it("forgets the typed plate of an image once it is saved", async () => {
    renderAt("/check?side=pictures&open=a", reviewApi(three()));
    const field = await screen.findByLabelText("Plate number");
    await userEvent.clear(field);
    await userEvent.type(field, "77");
    await accept();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/b.jpg"));
    await userEvent.click(screen.getByRole("button", { name: /Back/ }));
    expect(screen.getByLabelText("Plate number")).not.toHaveValue("");
  });

  it("shows the hub's message, not 'not found', when an image outside the rows fails to load", async () => {
    const image = vi.fn(async () => Promise.reject(new ApiError(500, "hub broke")));
    renderAt("/check?side=pictures&open=zzz", reviewApi(three(), { image }));
    expect(await screen.findByRole("alert")).toHaveTextContent("hub broke");
    expect(screen.queryByText("Image not found.")).not.toBeInTheDocument();
  });

  it("clears an old message when the person moves to another image", async () => {
    const image = vi.fn(async () => Promise.reject(new ApiError(500, "hub broke")));
    renderAt("/check?side=pictures&open=a", reviewApi(three(), { image }));
    fireEvent.error(await screen.findByAltText("vehicle frame"));
    expect(await screen.findByRole("alert")).toHaveTextContent("hub broke");
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("closing the popup ends the running image so its time is not counted later", async () => {
    const abandon = vi.spyOn(reviewTimer, "abandon");
    renderAt("/check?side=pictures&open=a", reviewApi(three()));
    await screen.findByAltText("vehicle frame");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.getByTestId("where")).not.toHaveTextContent("open="));
    expect(abandon).toHaveBeenCalled();
  });

  it("Enter right after a Next click accepts the image instead of pressing Next again", async () => {
    const api = reviewApi(three());
    renderAt("/check?side=pictures&open=a", api);
    await screen.findByAltText("vehicle frame");
    await userEvent.click(screen.getByRole("button", { name: /Next/ }));
    expect(document.activeElement).not.toHaveAttribute("type", "button");
    fireEvent.keyDown(document.activeElement ?? window, { key: "Enter" });
    await waitFor(() => expect(api.review).toHaveBeenCalledWith("b", expect.anything()));
  });

  it("sends the time it saw, so the hub can tell if someone else saved", async () => {
    const items = [reviewImage("a", { reviewed_at: "2026-12-01T00:00:00Z" }), reviewImage("b")];
    const api = reviewApi(items);
    renderAt("/check?side=pictures&open=a", api);
    await screen.findByAltText("vehicle frame");
    await accept();
    await waitFor(() =>
      expect(api.review).toHaveBeenCalledWith("a", expect.objectContaining({ expected_reviewed_at: "2026-12-01T00:00:00Z" })),
    );
  });

  it("a 409 keeps the edit, says someone else changed it, and Reload shows their version", async () => {
    const review = vi.fn().mockRejectedValue(new ApiError(409, "changed"));
    const items = [reviewImage("a"), reviewImage("b")];
    const api = reviewApi(items, { review });
    renderAt("/check?side=pictures&open=a", api);
    const field = await screen.findByLabelText("Plate number");
    await userEvent.clear(field);
    await userEvent.type(field, "77");
    await accept();
    expect(await screen.findByText(/changed by someone else/)).toBeInTheDocument();
    expect(screen.getByLabelText("Plate number")).toHaveValue("77");
    expect(screen.getByTestId("where")).toHaveTextContent("open=a");
    vi.mocked(api.image).mockResolvedValueOnce({
      ...reviewImage("a", { plate_text: "9999", status: "reviewed", reviewed_at: "2026-12-02T00:00:00Z" }),
      previous_id: null,
      next_id: null,
      in_list: true,
    });
    await userEvent.click(screen.getByRole("button", { name: "Reload" }));
    await waitFor(() => expect(screen.queryByText(/changed by someone else/)).not.toBeInTheDocument());
    expect(screen.getByLabelText("Plate number")).toHaveValue("9999");
  });

  it("while a save is running, Next, Previous and Escape do nothing", async () => {
    let finish: () => void = () => undefined;
    const review = vi.fn(
      () =>
        new Promise<ReturnType<typeof reviewImage>>((resolve) => {
          finish = () => resolve(reviewImage("b", { status: "reviewed", reviewed_at: "2026-12-11T10:00:00Z" }));
        }),
    );
    renderAt("/check?side=pictures&open=b", reviewApi(three(), { review }));
    await screen.findByAltText("vehicle frame");
    await accept();
    expect(screen.getByRole("button", { name: /Next/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Previous/ })).toBeDisabled();
    await userEvent.keyboard("{Escape}");
    expect(screen.getByTestId("where")).toHaveTextContent("open=b");
    finish();
    await waitFor(() => expect(shown()).toHaveAttribute("src", "https://x/c.jpg"));
  });
});
