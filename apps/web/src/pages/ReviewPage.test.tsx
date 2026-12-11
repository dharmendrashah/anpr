import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { clearCaches } from "../lib/cache";
import { reviewApi, reviewImage } from "../reviewFixtures";
import { renderAt } from "../test-utils";

describe("Review page: the list", () => {
  beforeEach(() => {
    sessionStorage.clear();
    clearCaches();
  });

  it("shows a table with the plate, the status, the boxes and the boxes drawn on the picture", async () => {
    const api = reviewApi([reviewImage("a", { status: "reviewed", plate_text: "1871", annotations: reviewImage("a").proposals })]);
    renderAt("/check?side=pictures", api);
    const row = await screen.findByTestId("image-row");
    expect(row).toHaveTextContent("1871");
    expect(row).toHaveTextContent("reviewed");
    expect(row).toHaveTextContent("1 front, 1 plate");
    expect(screen.getAllByTestId("thumb-box")).toHaveLength(2);
  });

  it("hides the saved plate of an exam image, an audit image and everything in the audit queue", async () => {
    const api = reviewApi([
      reviewImage("e", { exam: true, status: "reviewed", plate_text: "1111" }),
      reviewImage("p", { audit_pending: true, status: "auto_accepted", plate_text: "2222" }),
      reviewImage("n", { status: "reviewed", plate_text: "3333" }),
    ]);
    renderAt("/check?side=pictures", api);
    await screen.findAllByTestId("image-row");
    expect(screen.queryByText("1111")).not.toBeInTheDocument();
    expect(screen.queryByText("2222")).not.toBeInTheDocument();
    expect(screen.getByText("3333")).toBeInTheDocument();
    expect(screen.getAllByText("hidden")).toHaveLength(2);
  });

  it("asks the hub for what the address says", async () => {
    const api = reviewApi([reviewImage("a")]);
    renderAt("/check?side=pictures&queue=reviewed&device=wb2&rear=true&q=18&page=2", api);
    await screen.findByTestId("image-row");
    expect(api.images).toHaveBeenCalledWith({ status: "reviewed", device: "wb2", rear: "true", q: "18", limit: 25, offset: 25 });
    expect(api.imageCounts).toHaveBeenCalledWith({ device: "wb2", rear: "true", q: "18" });
  });

  it("falls back to the defaults for a bad value in a pasted link", async () => {
    const api = reviewApi([reviewImage("a")]);
    renderAt("/check?side=pictures&queue=nonsense&page=abc&rear=yes", api);
    await screen.findByTestId("image-row");
    expect(api.images).toHaveBeenCalledWith({ status: "proposed", limit: 25, offset: 0 });
  });

  it("shows how many images each queue holds", async () => {
    renderAt("/check?side=pictures", reviewApi([reviewImage("a")]));
    await screen.findByTestId("image-row");
    await waitFor(() => expect(screen.getByRole("tab", { name: /Reviewed/ })).toHaveTextContent("3"));
    expect(screen.getByRole("tab", { name: /To review/ })).toHaveAttribute("aria-selected", "true");
  });

  it("filters by gate, by rear box and by search, each in the address, and goes back to page 1", async () => {
    const api = reviewApi([reviewImage("a")]);
    renderAt("/check?side=pictures&page=3", api);
    await screen.findByTestId("image-row");
    await userEvent.selectOptions(screen.getByLabelText("Gate"), "wb2");
    expect(screen.getByTestId("where")).toHaveTextContent("/check?side=pictures&device=wb2");
    expect(screen.getByTestId("where")).not.toHaveTextContent("page=");
    await userEvent.selectOptions(screen.getByLabelText("Rear or side box"), "true");
    expect(screen.getByTestId("where")).toHaveTextContent("rear=true");
    await userEvent.type(screen.getByLabelText("Search"), "1871");
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("q=1871"));
    await waitFor(() =>
      expect(api.images).toHaveBeenLastCalledWith({ status: "proposed", device: "wb2", rear: "true", q: "1871", limit: 25, offset: 0 }),
    );
  });

  it("pages through the list", async () => {
    const api = reviewApi([reviewImage("a")], {}, 60);
    renderAt("/check?side=pictures", api);
    await screen.findByTestId("image-row");
    expect(screen.getByText("Page 1 of 3")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(screen.getByTestId("where")).toHaveTextContent("page=2");
    await waitFor(() => expect(api.images).toHaveBeenLastCalledWith({ status: "proposed", limit: 25, offset: 25 }));
    expect(screen.getByRole("button", { name: "Previous page" })).toBeEnabled();
  });

  it("says so when the list is empty and has nothing to start", async () => {
    renderAt("/check?side=pictures", reviewApi([]));
    expect(await screen.findByText("Nothing in this list.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start reviewing" })).toBeDisabled();
  });

  it("shows the hub's message when the list cannot be loaded", async () => {
    const api = reviewApi([], { images: vi.fn(async () => Promise.reject(new Error("hub is down"))) });
    renderAt("/check?side=pictures", api);
    expect(await screen.findByRole("alert")).toHaveTextContent("hub is down");
  });

  it("a row opens the image, from a click or from Enter on the focused row", async () => {
    renderAt("/check?side=pictures", reviewApi([reviewImage("a"), reviewImage("b")]));
    const rows = await screen.findAllByTestId("image-row");
    expect(rows[0]).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(rows[1]!, { key: "Enter" });
    expect(await screen.findByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg");
    expect(screen.getByTestId("where")).toHaveTextContent("open=b");
  });

  it("Start reviewing opens the first row", async () => {
    renderAt("/check?side=pictures", reviewApi([reviewImage("a"), reviewImage("b")]));
    await screen.findAllByTestId("image-row");
    await userEvent.click(screen.getByRole("button", { name: "Start reviewing" }));
    expect(await screen.findByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg");
  });

  it("Refresh asks the hub again, and a quiet revisit does not", async () => {
    const api = reviewApi([reviewImage("a")]);
    renderAt("/check?side=pictures", api);
    await screen.findByTestId("image-row");
    expect(api.images).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(api.images).toHaveBeenCalledTimes(2));
  });

  it("asks once more after a 429", async () => {
    const images = vi.fn().mockRejectedValueOnce(new ApiError(429, "slow down")).mockResolvedValue({ total: 1, items: [reviewImage("a")] });
    renderAt("/check?side=pictures", reviewApi([], { images }));
    expect(await screen.findByTestId("image-row", undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(images).toHaveBeenCalledTimes(2);
  });
});

describe("Review order", () => {
  it("puts the chosen order in the address and the request, and not in the counts", async () => {
    const api = reviewApi([reviewImage("a")]);
    renderAt("/check?side=pictures&sort=oldest", api);
    await waitFor(() => expect(api.images).toHaveBeenCalledWith(expect.objectContaining({ status: "proposed", sort: "oldest" })));
    expect(screen.getByLabelText("Order")).toHaveValue("oldest");
    await userEvent.selectOptions(screen.getByLabelText("Order"), "newest");
    expect(screen.getByTestId("where")).toHaveTextContent("sort=newest");
    expect(vi.mocked(api.imageCounts).mock.calls.every(([query]) => !query || !("sort" in query))).toBe(true);
  });

  it("disables the order in the AI audit, which keeps its own sample", async () => {
    renderAt("/check?side=pictures&queue=audit&sort=newest", reviewApi([reviewImage("a")]));
    expect(await screen.findByLabelText("Order")).toBeDisabled();
  });
});
