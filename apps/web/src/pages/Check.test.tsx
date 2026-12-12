import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { reviewApi, reviewImage } from "../reviewFixtures";
import { fakeApi, renderAt } from "../test-utils";

const where = () => screen.getByTestId("where").textContent;

describe("the old addresses lead to Check", () => {
  it("sends /captures to the gate side, keeping every parameter", async () => {
    renderAt("/captures?view=all&gate=gate-01&page=2");
    await waitFor(() => expect(where()).toBe("/check?side=gate&view=all&gate=gate-01&page=2"));
  });

  it("sends /captures/<id> to the gate side with the popup open", async () => {
    renderAt("/captures/evt-1?view=all");
    await waitFor(() => expect(where()).toBe("/check?side=gate&view=all&open=evt-1"));
  });

  it("sends /review to the pictures side, keeping every parameter and the 1-based page", async () => {
    renderAt("/review?queue=reviewed&open=a&page=2", reviewApi([reviewImage("a")]));
    await waitFor(() => expect(where()).toBe("/check?side=pictures&queue=reviewed&open=a&page=2"));
  });

  it("leaves the video and analytics addresses where they are", async () => {
    renderAt("/captures/analytics");
    await screen.findByText(/Capture analytics|analytics/i);
    expect(where()).toBe("/captures/analytics");
  });

  it("sends the overview's Start reviewing to the plates that are missing", async () => {
    const stats = {
      images: { total: 10, plates_typed: 0, plates_unreadable: 0, by_status: { proposed: 5 }, golden: 0, audit_pending: 0 },
      jobs: [],
    };
    renderAt("/overview", fakeApi({ stats: vi.fn(async () => stats) as never }));
    await userEvent.click(await screen.findByRole("button", { name: /Start reviewing/ }));
    await waitFor(() => expect(where()).toBe("/check?side=pictures&queue=needs_plate"));
  });
});

describe("the Check page", () => {
  it("shows the joined list when the address names no side or an unknown one", async () => {
    const api = fakeApi();
    renderAt("/check?side=nonsense", api);
    expect(await screen.findByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByText("56880")).toBeInTheDocument();
    expect(api.check).toHaveBeenCalled();
  });

  it("shows the gate side when the address asks for it", async () => {
    renderAt("/check?side=gate");
    expect(await screen.findByRole("button", { name: "From the gate" })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByText("56880")).toBeInTheDocument();
  });

  it("opens the pictures side from the address, with its own queue", async () => {
    const api = reviewApi([reviewImage("a")]);
    renderAt("/check?side=pictures&queue=reviewed", api);
    expect(await screen.findByRole("button", { name: "Older pictures" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(api.images).toHaveBeenCalledWith(expect.objectContaining({ status: "reviewed" })));
  });

  it("drops the other side's parameters when the side is switched, in both directions", async () => {
    renderAt("/check?side=gate&view=all&gate=gate-01&page=2");
    await userEvent.click(await screen.findByRole("button", { name: "Older pictures" }));
    expect(where()).toBe("/check?side=pictures");
    await userEvent.click(await screen.findByRole("button", { name: "From the gate" }));
    expect(where()).toBe("/check?side=gate");
    await userEvent.click(await screen.findByRole("button", { name: "All" }));
    expect(where()).toBe("/check");
  });

  it("opens a gate capture by its link, over the list", async () => {
    const api = fakeApi();
    renderAt("/check?side=gate&open=evt-1", api);
    await waitFor(() => expect(api.edgeEvent).toHaveBeenCalledWith("evt-1", expect.anything()));
  });

  it("opens a picture by its link, over the list", async () => {
    const api = reviewApi([reviewImage("a")]);
    renderAt("/check?side=pictures&open=a", api);
    expect(await screen.findByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg");
  });
});

describe("the counts line", () => {
  it("links each count to the list behind it and states the corrected share as plain text", async () => {
    renderAt("/check");
    const look = await screen.findByRole("link", { name: "3 gate captures need a look" });
    expect(look).toHaveAttribute("href", "/check?side=gate&view=needs-look");
    expect(await screen.findByRole("link", { name: "113 pictures need a plate" })).toHaveAttribute("href", "/check?side=pictures&queue=needs_plate");
    const line = screen.getByTestId("counts-line");
    expect(line).toHaveTextContent("2 of 6 gate checks since the last training run were corrected or not a front");
    expect(line.querySelectorAll("a")).toHaveLength(3);
  });

  it("links the one-by-one page for new captures from the tabs", async () => {
    renderAt("/check");
    expect(await screen.findByRole("link", { name: "Check one by one" })).toHaveAttribute("href", "/check/run?run=new");
  });

  it("links the fronts with no close-or-far answer to the one-by-one page, asking for a 30 day count", async () => {
    const api = fakeApi({ edgeEvents: vi.fn(async (query) => ({ items: [], total: query.near ? 132 : 3, counts: { all: 12, needs_look: 3, checked: 1, wrong: 1 } })) as never });
    renderAt("/check", api);
    const link = await screen.findByRole("link", { name: "Fronts with no close-or-far answer: 132" });
    expect(link).toHaveAttribute("href", "/check/run");
    expect(api.edgeEvents).toHaveBeenCalledWith(expect.objectContaining({ view: "all", near: "unanswered", hours: 720, limit: 1 }));
  });

  it("leaves that link out when none are waiting or the count cannot be read", async () => {
    renderAt("/check", fakeApi({ edgeEvents: vi.fn(async (query) => ({ items: [], total: 0, counts: { all: 1, needs_look: query.near ? 0 : 3, checked: 0, wrong: 0 } })) as never }));
    await screen.findByRole("link", { name: "3 gate captures need a look" });
    expect(screen.queryByText(/no close-or-far answer/)).toBeNull();
  });

  it("says nothing about that link when its call fails", async () => {
    renderAt("/check", fakeApi({ edgeEvents: vi.fn(async (query) => {
      if (query.near) throw new Error("HTTP 500");
      return { items: [], total: 1, counts: { all: 1, needs_look: 3, checked: 0, wrong: 0 } };
    }) as never }));
    await screen.findByRole("link", { name: "3 gate captures need a look" });
    expect(screen.queryByText(/no close-or-far answer/)).toBeNull();
  });

  it("leaves out a count it could not read, and says nothing when none could be read", async () => {
    const down = () => Promise.reject(new Error("HTTP 500"));
    renderAt("/check", fakeApi({ imageCounts: vi.fn(down) as never, trainingTally: vi.fn(down) as never }));
    expect(await screen.findByRole("link", { name: "3 gate captures need a look" })).toBeInTheDocument();
    expect(screen.queryByText(/pictures need a plate/)).toBeNull();
    expect(screen.getByTestId("counts-line")).not.toHaveTextContent("training run");
  });
});
