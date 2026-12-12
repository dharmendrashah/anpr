import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import type { Annotation } from "../api/types.gen";
import { boxesFromDetections, toCaptureBody } from "../lib/captureReview";
import { capture, checkItem, fakeApi, renderAt } from "../test-utils";

const where = () => screen.getByTestId("where").textContent;
const FRONT: Annotation = { class_id: 1, box: { cx: 0.5, cy: 0.4, w: 0.4, h: 0.5 }, confidence: 0.91, origin: "ai" };
const PLATE: Annotation = { class_id: 0, box: { cx: 0.5, cy: 0.7, w: 0.1, h: 0.05 }, confidence: 0.53, origin: "ai" };
const REAR: Annotation = { class_id: 2, box: { cx: 0.5, cy: 0.4, w: 0.4, h: 0.5 }, confidence: 0.6, origin: "ai" };

const item = (n: number, detections: readonly Annotation[] = [FRONT, PLATE], over = {}) =>
  checkItem({ id: `evt-${n}`, image_url: `https://x/${n}.jpg`, event: capture(`evt-${n}`, { image_url: `https://x/${n}.jpg`, detections: [...detections], digits: `${n}0000`.slice(0, 5) }), ...over });

function hub(items = [item(1), item(2), item(3), item(4)], over = {}) {
  return fakeApi({
    check: vi.fn(async (query) => {
      const total = query.near ? 7 : items.length;
      const offset = query.near ? 0 : (query.offset ?? 0);
      return { items: query.near ? [] : items.slice(offset, offset + (query.limit ?? 50)), total, counts: { all: 5, needs_look: 3, checked: 1, wrong: 1, audit: 0 } };
    }) as never,
    reviewCapture: vi.fn(async (id: string) => capture(id)) as never,
    undoCaptureReview: vi.fn(async (id: string) => capture(id)) as never,
    ...over,
  });
}

const sent = (api: ReturnType<typeof hub>, call = 0) => (api.reviewCapture as ReturnType<typeof vi.fn>).mock.calls[call] as [string, unknown];
const deviceBoxes = boxesFromDetections(capture().detections);

describe("checking new captures one at a time", () => {
  it("asks the five answers, with the picture and its boxes", async () => {
    renderAt("/check/run?run=new", hub());
    expect(await screen.findByText("What is this?")).toBeInTheDocument();
    expect(screen.getByAltText("The vehicle frame")).toHaveAttribute("src", "https://x/1.jpg");
    expect(screen.getAllByTestId("picture-box")).toHaveLength(2);
    for (const name of [/Front, close enough/, /Front, too far/, /Back of the vehicle/, /Side of the vehicle/, /No vehicle/, /Skip/])
      expect(screen.getByRole("button", { name })).toBeEnabled();
    expect(screen.getByTestId("run-counts")).toHaveTextContent("about 4 left");
  });

  it("asks for the new captures of the gate, newest first", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await screen.findByText("What is this?");
    expect(api.check).toHaveBeenCalledWith(expect.objectContaining({ source: "gate", view: "needs-look", sort: "newest", limit: 50, offset: 0 }));
  });

  it("saves a rear, a side or no vehicle at once, as the old page does", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await userEvent.click(await screen.findByRole("button", { name: /Back of the vehicle/ }));
    await userEvent.click(await screen.findByRole("button", { name: /Side of the vehicle/ }));
    await userEvent.click(await screen.findByRole("button", { name: /No vehicle/ }));
    await waitFor(() => expect(api.reviewCapture).toHaveBeenCalledTimes(3));
    expect(sent(api, 0)).toEqual(["evt-1", toCaptureBody(false, null, "rear", [], { text: "", unreadable: true })]);
    expect(sent(api, 1)).toEqual(["evt-2", { front: false, not_front_kind: "side" }]);
    expect(sent(api, 2)).toEqual(["evt-3", { front: false, not_front_kind: "no_vehicle" }]);
    expect(await screen.findByText("Saved: no vehicle.")).toBeInTheDocument();
  });

  it("saves too far with the plate marked unreadable, keeping the boxes the device drew", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await userEvent.click(await screen.findByRole("button", { name: /Front, too far/ }));
    await waitFor(() => expect(api.reviewCapture).toHaveBeenCalledTimes(1));
    expect(sent(api)).toEqual(["evt-1", toCaptureBody(true, false, null, deviceBoxes, { text: "", unreadable: true })]);
    expect(await screen.findByText("Saved: front, too far.")).toBeInTheDocument();
  });

  it("asks for the plate after close enough, and saves what was typed", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await userEvent.click(await screen.findByRole("button", { name: /Front, close enough/ }));
    expect(await screen.findByText("Type the plate")).toBeInTheDocument();
    expect(api.reviewCapture).not.toHaveBeenCalled();
    const field = screen.getByLabelText("Plate");
    expect(field).toHaveFocus();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.type(field, "56300");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(api.reviewCapture).toHaveBeenCalledTimes(1));
    expect(sent(api)).toEqual(["evt-1", toCaptureBody(true, true, null, deviceBoxes, { text: "56300", unreadable: false })]);
    expect(await screen.findByText("Saved: front, close enough.")).toBeInTheDocument();
  });

  it("does not take the keys 1 to 5 as answers while the plate is typed", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await userEvent.click(await screen.findByRole("button", { name: /Front, close enough/ }));
    await userEvent.type(screen.getByLabelText("Plate"), "3 4 5 s");
    expect(api.reviewCapture).not.toHaveBeenCalled();
  });

  it("starts the plate from the gate's read, and does not save until it is confirmed", async () => {
    const api = hub([item(1, [FRONT, PLATE], { event: capture("evt-1", { digits: "56880", letters: null, detections: [FRONT, PLATE] }) })]);
    renderAt("/check/run?run=new", api);
    await userEvent.click(await screen.findByRole("button", { name: /Front, close enough/ }));
    await userEvent.click(screen.getByRole("button", { name: "Use 56880 (gate read)" }));
    expect(screen.getByLabelText("Plate")).toHaveValue("56880");
    expect(api.reviewCapture).not.toHaveBeenCalled();
  });

  it("saves a plate that cannot be read as close enough with no text", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await userEvent.click(await screen.findByRole("button", { name: /Front, close enough/ }));
    await userEvent.click(screen.getByRole("button", { name: "Can't read it" }));
    await waitFor(() => expect(api.reviewCapture).toHaveBeenCalledTimes(1));
    expect(sent(api)).toEqual(["evt-1", toCaptureBody(true, true, null, deviceBoxes, { text: "", unreadable: true })]);
  });

  it("goes back to the five answers with Escape or Change answer", async () => {
    renderAt("/check/run?run=new", hub());
    await userEvent.click(await screen.findByRole("button", { name: /Front, close enough/ }));
    await userEvent.keyboard("{Escape}");
    expect(await screen.findByText("What is this?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Front, close enough/ }));
    await userEvent.click(screen.getByRole("button", { name: /Change answer/ }));
    expect(await screen.findByText("What is this?")).toBeInTheDocument();
  });

  it("will not call it a front when there is no front box, and points to the full editor", async () => {
    renderAt("/check/run?run=new", hub([item(1, [PLATE])]));
    expect(await screen.findByText(/There is no front box/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Front, close enough/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Front, too far/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Back of the vehicle/ })).toBeEnabled();
    expect(screen.getByRole("link", { name: "Full editor" })).toHaveAttribute("href", "/check?side=gate&open=evt-1");
  });

  it("lets a second front box be deleted, then the answer works", async () => {
    const api = hub([item(1, [FRONT, { ...FRONT, box: { ...FRONT.box, cx: 0.2 } }, PLATE])]);
    renderAt("/check/run?run=new", api);
    expect(await screen.findByText(/Keep only the vehicle nearest the camera/)).toBeInTheDocument();
    await userEvent.click(screen.getAllByTestId("picture-box")[1]!);
    await userEvent.click(screen.getByRole("button", { name: "Delete box" }));
    expect(screen.queryByText(/Keep only the vehicle/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /Front, too far/ }));
    await waitFor(() => expect(api.reviewCapture).toHaveBeenCalledTimes(1));
    expect((sent(api)[1] as { annotations: unknown[] }).annotations).toHaveLength(2);
  });

  it("blocks a rear box on a front, and says why", async () => {
    renderAt("/check/run?run=new", hub([item(1, [FRONT, REAR, PLATE])]));
    expect(await screen.findByText("A rear or side must not overlap a front. Delete the front first.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Front, close enough/ })).toBeDisabled();
  });

  it("answers with the keys 1 to 5 and skips with S", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await screen.findByText("What is this?");
    await userEvent.keyboard("3");
    await waitFor(() => expect(api.reviewCapture).toHaveBeenCalledTimes(1));
    await screen.findByText("Saved: back of the vehicle.");
    await userEvent.keyboard("s");
    expect(await screen.findByText(/skipped 1/)).toBeInTheDocument();
    await userEvent.keyboard("2");
    await waitFor(() => expect(api.reviewCapture).toHaveBeenCalledTimes(2));
    expect(sent(api, 1)[0]).toBe("evt-3");
  });

  it("takes an answer back by deleting the check", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await userEvent.click(await screen.findByRole("button", { name: /No vehicle/ }));
    await userEvent.click(await screen.findByRole("button", { name: /Undo/ }));
    await waitFor(() => expect(api.undoCaptureReview).toHaveBeenCalledWith("evt-1"));
    expect(await screen.findByText("Answer taken back.")).toBeInTheDocument();
    expect(screen.getByTestId("run-counts")).toHaveTextContent("checked now: 0");
  });

  it("stays on the capture when a save fails, and a second tap tries again", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await screen.findByText("What is this?");
    (api.reviewCapture as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new ApiError(500, "hub down"));
    await userEvent.click(screen.getByRole("button", { name: /Side of the vehicle/ }));
    expect(await screen.findByText(/Not saved: hub down/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Side of the vehicle/ }));
    expect(await screen.findByText("Saved: side of the vehicle.")).toBeInTheDocument();
  });

  it("shows the hub's own message when the capture is locked, and tries the same capture again", async () => {
    const api = hub();
    renderAt("/check/run?run=new", api);
    await screen.findByText("What is this?");
    (api.reviewCapture as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new ApiError(409, "this picture is an exam picture"));
    await userEvent.click(screen.getByRole("button", { name: /No vehicle/ }));
    expect(await screen.findByText(/this picture is an exam picture/)).toBeInTheDocument();
    expect(where()).toBe("/check/run?run=new");
  });

  it("leaves out a capture with no picture, and an audit capture", async () => {
    const api = hub([item(1, [FRONT, PLATE], { image_url: null, event: capture("evt-1", { image_url: null }) }), item(2, [FRONT, PLATE], { blind: true }), item(3)]);
    renderAt("/check/run?run=new", api);
    await screen.findByText("What is this?");
    expect(screen.getByAltText("The vehicle frame")).toHaveAttribute("src", "https://x/3.jpg");
  });

  it("offers the other queue only when it has work", async () => {
    renderAt("/check/run?run=new", hub());
    expect(await screen.findByRole("link", { name: "Fronts with no close-or-far answer" })).toHaveAttribute("href", "/check/run");
  });

  it("offers no switch when the other queue is empty", async () => {
    const api = hub(undefined, {
      check: vi.fn(async (query) => ({ items: query.near ? [] : [item(1)], total: query.near ? 0 : 1, counts: { all: 1, needs_look: 1, checked: 0, wrong: 0, audit: 0 } })),
    });
    renderAt("/check/run?run=new", api);
    await screen.findByText("What is this?");
    expect(screen.queryByRole("link", { name: "Fronts with no close-or-far answer" })).toBeNull();
  });

  it("says all is done when nothing is waiting", async () => {
    renderAt("/check/run?run=new", hub([]));
    expect(await screen.findByText("All done. Nothing is waiting here.")).toBeInTheDocument();
  });

  it("uses plain words, with no raw class names", async () => {
    const { container } = renderAt("/check/run?run=new", hub());
    await screen.findByText("What is this?");
    expect(container.textContent).not.toMatch(/truck_front|rear_side|champion|mAP/);
  });
});
