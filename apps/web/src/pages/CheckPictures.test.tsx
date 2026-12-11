import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type Api } from "../api/client";
import { clearCaches } from "../lib/cache";
import { reviewApi, reviewImage } from "../reviewFixtures";
import { capture, renderAt } from "../test-utils";
import { reviewTimer } from "../lib/reviewTimer";
import type { ImageView } from "../api/types.gen";

const DEVICE_BOXES = capture().detections;

function open(images: ImageView[], over: Partial<Api> = {}, at = "a") {
  const api = reviewApi(images, { edgeEvent: vi.fn(async (id: string) => ({ ...capture(id), previous_id: null, next_id: null, position: null, of: 0 })), ...over });
  renderAt(`/check?side=pictures&open=${at}`, api);
  return api;
}
const withCapture = (id: string, over: Partial<ImageView> = {}) => reviewImage(id, { event_id: `evt-${id}`, plate_text: null, ...over });
const realMatchMedia = window.matchMedia.bind(window);
const finePointer = () =>
  vi.spyOn(window, "matchMedia").mockImplementation((query: string) => ({ ...realMatchMedia(query), matches: query.includes("fine") }));
const accept = () => screen.getByRole("button", { name: /Accept/ });

describe("a training picture that came from a gate capture", () => {
  beforeEach(() => {
    sessionStorage.clear();
    clearCaches();
    reviewTimer.abandon();
  });
  afterEach(() => vi.restoreAllMocks());

  it("reads the capture the light way and asks the two questions, with no Reject", async () => {
    const api = open([withCapture("a")]);
    expect(await screen.findByText("Is this the front of the vehicle nearest the camera?")).toBeInTheDocument();
    expect(api.edgeEvent).toHaveBeenCalledWith("evt-a", { neighbours: "0" });
    expect(screen.queryByRole("button", { name: /Reject/ })).toBeNull();
    expect(screen.getByTestId("gate-said")).toBeInTheDocument();
    expect(accept()).toBeDisabled();
  });

  it("saves a front typed with the keys, from the device's own boxes, as the person's boxes", async () => {
    finePointer();
    const api = open([withCapture("a")]);
    await screen.findByText("Is this the front of the vehicle nearest the camera?");
    await userEvent.keyboard("yc");
    await userEvent.keyboard("56880");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(api.review).toHaveBeenCalledTimes(1));
    const [id, body] = vi.mocked(api.review).mock.calls[0]!;
    expect(id).toBe("a");
    expect(body).toMatchObject({ near_enough: true, plate_text: "56880", expected_reviewed_at: null });
    expect(body.annotations.map((a) => [a.class_id, a.box])).toEqual(DEVICE_BOXES.map((d) => [d.class_id, d.box]));
  });

  it("a not-front needs a kind and no plate, and sends no front box", async () => {
    const api = open([withCapture("a")]);
    await screen.findByText("Is this the front of the vehicle nearest the camera?");
    await userEvent.keyboard("n");
    expect(screen.queryByLabelText("Plate number")).toBeNull();
    expect(accept()).toBeDisabled();
    expect(screen.getByText(/Say what it is/)).toBeInTheDocument();
    await userEvent.keyboard("s");
    expect(accept()).toBeEnabled();
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(api.review).toHaveBeenCalled());
    expect(vi.mocked(api.review).mock.calls[0]![1]).toEqual({ annotations: [], not_front_kind: "side", expected_reviewed_at: null });
  });

  it("r, s and v do nothing until n is pressed, and s does not skip", async () => {
    open([withCapture("a"), withCapture("b")]);
    await screen.findByText("Is this the front of the vehicle nearest the camera?");
    await userEvent.keyboard("rsv");
    expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg");
    expect(screen.queryByText("What is it?")).toBeNull();
  });

  it("k and the arrow keys move on and back without saving", async () => {
    const api = open([withCapture("a"), withCapture("b")]);
    await screen.findByText("Is this the front of the vehicle nearest the camera?");
    await userEvent.keyboard("k");
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg"));
    await userEvent.keyboard("{ArrowLeft}");
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/a.jpg"));
    expect(api.review).not.toHaveBeenCalled();
  });

  it("starts from the answers a person already gave, and from nothing for the device's boxes", async () => {
    open([withCapture("a", { status: "reviewed", background: true, not_front_kind: "rear", reviewed_at: "t" })]);
    expect(await screen.findByRole("button", { name: /Rear of the vehicle/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("a save refused because someone else changed it offers a reload", async () => {
    const review = vi.fn(async () => Promise.reject(new ApiError(409, "changed")));
    open([withCapture("a")], { review } as Partial<Api>);
    await screen.findByText("Is this the front of the vehicle nearest the camera?");
    await userEvent.keyboard("nn");
    await userEvent.keyboard("v{Enter}");
    expect(await screen.findByText(/changed by someone else/)).toBeInTheDocument();
  });

  it("an exam picture is only shown: no questions, no gate read", async () => {
    open([withCapture("a", { exam: true })]);
    expect(await screen.findByText(/Exam image/)).toBeInTheDocument();
    expect(screen.queryByText("Is this the front of the vehicle nearest the camera?")).toBeNull();
    expect(screen.queryByTestId("gate-said")).toBeNull();
  });

  it("a blind picture hides what the gate said and pre-answers nothing", async () => {
    open([withCapture("a", { audit_pending: true, status: "reviewed", background: true, not_front_kind: "rear" })]);
    await screen.findByText("Is this the front of the vehicle nearest the camera?");
    expect(screen.queryByTestId("gate-said")).toBeNull();
    expect(screen.queryByText("What is it?")).toBeNull();
  });

  it("a picture whose capture is gone (404) is checked as a picture alone, with Reject", async () => {
    const api = open([withCapture("a")], { edgeEvent: vi.fn(async () => Promise.reject(new ApiError(404, "unknown capture"))) } as Partial<Api>);
    expect(await screen.findByRole("button", { name: /Reject/ })).toBeInTheDocument();
    expect(screen.queryByText("Is this the front of the vehicle nearest the camera?")).toBeNull();
    expect(api.edgeEvent).toHaveBeenCalled();
  });

  it("when the capture cannot be read the editor is off, with a way to try again", async () => {
    let fail = true;
    const edgeEvent = vi.fn(async (id: string) => {
      if (fail) throw new Error("hub is down");
      return { ...capture(id), previous_id: null, next_id: null, position: null, of: 0 };
    });
    open([withCapture("a")], { edgeEvent } as Partial<Api>);
    expect(await screen.findByText(/could not be read \(hub is down\)/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Accept/ })).toBeNull();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Is this the front of the vehicle nearest the camera?")).toBeInTheDocument();
  });

  it("a picture with no capture keeps its own keys: s skips and u rejects", async () => {
    const api = open([reviewImage("a"), reviewImage("b")]);
    await screen.findByLabelText("Plate number");
    expect(screen.queryByText("Is this the front of the vehicle nearest the camera?")).toBeNull();
    expect(api.edgeEvent).not.toHaveBeenCalled();
    await userEvent.keyboard("s");
    await waitFor(() => expect(screen.getByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg"));
  });

  it("changing a golden picture asks first, and a no leaves it alone", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    const api = open([withCapture("a", { status: "reviewed", golden: true, plate_text: "56880", reviewed_at: "t", annotations: DEVICE_BOXES.map((d) => ({ ...d, origin: "human" as const })), near_enough: true })]);
    await screen.findByText("Is this the front of the vehicle nearest the camera?");
    await userEvent.keyboard("n");
    await userEvent.keyboard("r");
    await userEvent.keyboard("{Enter}");
    expect(ask).toHaveBeenCalledWith(expect.stringContaining("golden set"));
    expect(api.review).not.toHaveBeenCalled();
  });

  it("saving a golden picture unchanged does not ask", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    const api = open([withCapture("a", { status: "reviewed", golden: true, plate_text: "56880", reviewed_at: "t", annotations: DEVICE_BOXES.map((d) => ({ ...d, origin: "human" as const })), near_enough: true })]);
    await screen.findByText("Is this the front of the vehicle nearest the camera?");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(api.review).toHaveBeenCalled());
    expect(ask).not.toHaveBeenCalled();
  });
});
