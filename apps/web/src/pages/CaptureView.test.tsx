import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { detail, fakeApi, renderAt } from "../test-utils";

describe("capture page", () => {
  it("shows the picture with its boxes, the read and why it is here", async () => {
    renderAt("/captures/evt-1");
    expect(await screen.findByText("56880")).toBeInTheDocument();
    expect(screen.getAllByTestId("detection-box")).toHaveLength(2);
    expect(screen.getByText("Unsure read")).toBeInTheDocument();
    expect(screen.getByText("Frames disagree")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Vehicle at WB01 in" })).toHaveAttribute("src", "https://signed.example/x.jpg");
  });

  it("lists each step in a table with what it found and how long it took", async () => {
    renderAt("/captures/evt-1");
    await screen.findByText("56880");
    expect(within(screen.getByTestId("step-vehicle")).getByText("72 ms")).toBeInTheDocument();
    expect(within(screen.getByTestId("step-ocr")).getByText(/56880 · 43% sure · 2 of 16 frames agree · held for review/)).toBeInTheDocument();
    expect(within(screen.getByTestId("step-backend")).getByText("not asked: the read was held")).toBeInTheDocument();
    expect(within(screen.getByTestId("step-total")).getByText("211 ms")).toBeInTheDocument();
  });

  it("asks the hub for this capture with the filters from the address, so it can find its neighbours", async () => {
    const { api } = renderAt("/captures/evt-1?view=all&gate=gate-01&sort=oldest");
    await screen.findByText("56880");
    expect(api.edgeEvent).toHaveBeenCalledWith("evt-1", expect.objectContaining({ view: "all", device: "gate-01", sort: "oldest" }));
  });

  it("moves to the next capture and keeps the filters in the address", async () => {
    renderAt("/captures/evt-1?view=all&camera=cam-1");
    await screen.findByText("56880");
    expect(screen.getByText("1 of 3")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous capture" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Next capture" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/captures/evt-2?view=all&camera=cam-1");
  });

  it("moves with the arrow keys", async () => {
    const order = ["evt-1", "evt-2", "evt-3"];
    const edgeEvent = vi.fn(async (id: string) => {
      const at = order.indexOf(id);
      return detail(id, { previous_id: order[at - 1] ?? null, next_id: order[at + 1] ?? null, position: at + 1 });
    });
    renderAt("/captures/evt-2", fakeApi({ edgeEvent }));
    await screen.findByText("2 of 3");
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByTestId("where")).toHaveTextContent("/captures/evt-3");
    await screen.findByText("3 of 3");
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByTestId("where")).toHaveTextContent("/captures/evt-3"); // the last one: nowhere to go
    await userEvent.keyboard("{ArrowLeft}");
    await screen.findByText("2 of 3");
    await userEvent.keyboard("{ArrowLeft}");
    await screen.findByText("1 of 3");
    expect(screen.getByTestId("where")).toHaveTextContent("/captures/evt-1");
  });

  it("goes back to the list with the same filters", async () => {
    renderAt("/captures/evt-1?view=all&camera=cam-1");
    await screen.findByText("56880");
    await userEvent.click(screen.getByRole("link", { name: /Captures/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/captures?view=all&camera=cam-1");
  });

  it("opens a capture that is not in the list, without a place in it", async () => {
    renderAt("/captures/evt-9", fakeApi({ edgeEvent: vi.fn(async () => detail("evt-9", { position: null, previous_id: null, next_id: null })) }));
    expect(await screen.findByText("56880")).toBeInTheDocument();
    expect(screen.queryByText(/ of 3/)).not.toBeInTheDocument();
  });

  it("says plainly when the capture does not exist, and links back", async () => {
    renderAt("/captures/ghost", fakeApi({ edgeEvent: vi.fn(async () => Promise.reject(new Error("unknown capture 'ghost'"))) }));
    expect(await screen.findByText("unknown capture 'ghost'")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the captures" })).toBeInTheDocument();
  });

  it("shows what a person decided when the capture was already checked", async () => {
    renderAt("/captures/evt-1", fakeApi({ edgeEvent: vi.fn(async () => detail("evt-1", { reasons: [], review: { outcome: "not_front", checked_at: "t", plate: null, image_id: null } })) }));
    expect(await screen.findByText("Not a front")).toBeInTheDocument();
  });

  it("says the picture has not arrived when it has not", async () => {
    renderAt("/captures/evt-1", fakeApi({ edgeEvent: vi.fn(async () => detail("evt-1", { image_url: null })) }));
    expect(await screen.findByText("Picture not received yet")).toBeInTheDocument();
  });
});
