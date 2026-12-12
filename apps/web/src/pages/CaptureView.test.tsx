import { reviewImage } from "../reviewFixtures";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { checkItem, detail, fakeApi, renderAt } from "../test-utils";

/** A check list holding three captures, as the page the popup is opened from. */
const rows = (ids = ["evt-1", "evt-2", "evt-3"]) =>
  vi.fn(async () => ({ items: ids.map((id) => checkItem({ id })), total: ids.length, counts: { all: 3, needs_look: 3, checked: 0, wrong: 0, audit: 0 } })) as never;

const plateIn = async () => within(await screen.findByRole("dialog")).findByText("56880");

describe("capture popup", () => {
  it("shows the picture with its boxes, the read and why it is here", async () => {
    renderAt("/check?open=evt-1");
    expect(await plateIn()).toBeInTheDocument();
    expect(screen.getAllByTestId("detection-box")).toHaveLength(2);
    const popup = within(screen.getByRole("dialog"));
    expect(popup.getByText("Unsure read")).toBeInTheDocument();
    expect(popup.getByText("Frames disagree")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Vehicle at WB01 in" })).toHaveAttribute("src", "https://signed.example/x.jpg");
  });

  it("lists each step in a table with what it found and how long it took", async () => {
    renderAt("/check?open=evt-1");
    await plateIn();
    expect(within(screen.getByTestId("step-vehicle")).getByText("72 ms")).toBeInTheDocument();
    expect(within(screen.getByTestId("step-ocr")).getByText(/56880 · 43% sure · 2 of 16 frames agree · held for review/)).toBeInTheDocument();
    expect(within(screen.getByTestId("step-backend")).getByText("not asked: the read was held")).toBeInTheDocument();
    expect(within(screen.getByTestId("step-total")).getByText("211 ms")).toBeInTheDocument();
  });

  it("says which camera settings version took the picture and how wide the plate was", async () => {
    renderAt("/check?open=evt-1");
    expect(await screen.findByText(/Camera settings v1\. The plate was 112 px wide\./)).toBeInTheDocument();
  });

  it("asks the hub for this capture with the filters from the address, so it can find its neighbours", async () => {
    const { api } = renderAt("/check?open=evt-1&view=all&gate=gate-01&sort=oldest");
    await plateIn();
    expect(api.edgeEvent).toHaveBeenCalledWith("evt-1", expect.objectContaining({ view: "all", device: "gate-01", sort: "oldest" }));
  });

  it("moves to the next capture and keeps the filters in the address", async () => {
    renderAt("/check?open=evt-1&view=all&camera=cam-1", fakeApi({ check: rows() }));
    await plateIn();
    expect(screen.getByText("1 of 3")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/check?open=evt-2&view=all&camera=cam-1");
  });

  it("moves with the arrow keys", async () => {
    const order = ["evt-1", "evt-2", "evt-3"];
    const edgeEvent = vi.fn(async (id: string) => {
      const at = order.indexOf(id);
      return detail(id, { previous_id: order[at - 1] ?? null, next_id: order[at + 1] ?? null, position: at + 1 });
    });
    renderAt("/check?open=evt-2", fakeApi({ edgeEvent, check: rows() }));
    await screen.findByText("2 of 3");
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByTestId("where")).toHaveTextContent("/check?open=evt-3");
    await screen.findByText("3 of 3");
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByTestId("where")).toHaveTextContent("/check?open=evt-3"); // the last one: nowhere to go
    await userEvent.keyboard("{ArrowLeft}");
    await screen.findByText("2 of 3");
    await userEvent.keyboard("{ArrowLeft}");
    await screen.findByText("1 of 3");
    expect(screen.getByTestId("where")).toHaveTextContent("/check?open=evt-1");
  });

  it("closes back to the list with the same filters", async () => {
    renderAt("/check?open=evt-1&view=all&camera=cam-1");
    await plateIn();
    await userEvent.keyboard("{Escape}");
    expect(screen.getByTestId("where")).toHaveTextContent("/check?view=all&camera=cam-1");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("opens a capture that is not in the list, without a place in it", async () => {
    renderAt("/check?open=evt-9", fakeApi({ edgeEvent: vi.fn(async () => detail("evt-9", { position: null, previous_id: null, next_id: null })) }));
    expect(await plateIn()).toBeInTheDocument();
    expect(screen.queryByText(/ of 3/)).not.toBeInTheDocument();
  });

  it("says plainly when the capture does not exist, and links back", async () => {
    renderAt("/check?open=ghost", fakeApi({ edgeEvent: vi.fn(async () => Promise.reject(new Error("unknown capture 'ghost'"))) }));
    expect(await screen.findByText("unknown capture 'ghost'")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back to the captures" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("shows what a person decided when the capture was already checked", async () => {
    renderAt("/check?open=evt-1", fakeApi({ edgeEvent: vi.fn(async () => detail("evt-1", { reasons: [], review: { outcome: "not_front", checked_at: "t", plate: null, near_enough: null, not_front_kind: null, image_id: null, via: null } })) }));
    expect(await screen.findByText("Not a front")).toBeInTheDocument();
  });

  it("says the picture has not arrived when it has not", async () => {
    renderAt("/check?open=evt-1", fakeApi({ edgeEvent: vi.fn(async () => detail("evt-1", { image_url: null })) }));
    expect(await screen.findByText("Picture not received yet")).toBeInTheDocument();
  });
});

describe("audit, typed blind", () => {
  const proposal = { readable: true, digits: "56880", letters: null, confidence: 0.9, model: "m", asked_at: "t" };

  it("opens straight in the check and hides what the device, the backend and Gemini said", async () => {
    const edgeEvent = vi.fn(async () => detail("evt-1", { proposal } as never));
    const { api } = renderAt("/check?side=gate&open=evt-1&view=audit", fakeApi({ edgeEvent }));
    await userEvent.click(await screen.findByRole("button", { name: /Yes \(Y\)/ }));
    const input = await screen.findByLabelText("What does the plate say?");
    expect(input).toHaveValue("");
    expect(screen.queryByText("56880")).not.toBeInTheDocument();
    expect(screen.queryByTestId("proposal")).not.toBeInTheDocument();
    expect(screen.queryByText("Backend confirms this trip")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Check this capture" })).not.toBeInTheDocument();
    expect(api.proposePlate).not.toHaveBeenCalled();
  });

  it("goes from the two answers straight to typing the plate, and Enter saves it", async () => {
    const edgeEvent = vi.fn(async () => detail("evt-1", { proposal } as never));
    const reviewCapture = vi.fn(async (_id: string, _body: unknown) => detail());
    renderAt("/check?side=gate&open=evt-1&view=audit", fakeApi({ edgeEvent, reviewCapture }));
    await screen.findByRole("button", { name: /Yes \(Y\)/ });
    await userEvent.keyboard("yc");
    expect(screen.getByLabelText("What does the plate say?")).toHaveFocus();
    await userEvent.keyboard("56880");
    expect(screen.getByLabelText("What does the plate say?")).toHaveValue("56880");
    await userEvent.keyboard("{Enter}");
    expect(reviewCapture.mock.calls[0]?.[1]).toMatchObject({ plate_text: "56880", near_enough: true });
  });

  it("shows the read again once the capture has been checked", async () => {
    const edgeEvent = vi.fn(async () => detail("evt-1", { reasons: [], review: { outcome: "right", checked_at: "t", plate: "56880", near_enough: null, not_front_kind: null, image_id: null, via: null } }));
    renderAt("/check?side=gate&open=evt-1&view=audit", fakeApi({ edgeEvent }));
    expect(await plateIn()).toBeInTheDocument();
  });
});

describe("moving between captures", () => {
  const order = ["evt-1", "evt-2", "evt-3"];
  const edgeEvent = () =>
    vi.fn(async (id: string) => {
      const at = order.indexOf(id);
      return detail(id, { previous_id: order[at - 1] ?? null, next_id: order[at + 1] ?? null, position: at + 1 });
    });

  it("fetches the neighbours ahead, so next and back do not ask the hub again", async () => {
    const api = fakeApi({ edgeEvent: edgeEvent() });
    renderAt("/check?open=evt-2", api);
    await screen.findByText("2 of 3");
    await vi.waitFor(() => expect(api.edgeEvent).toHaveBeenCalledTimes(3));
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByText("3 of 3");
    await userEvent.click(screen.getByRole("button", { name: "Previous" }));
    await screen.findByText("2 of 3");
    expect(api.edgeEvent).toHaveBeenCalledTimes(3);
  });

  it("keeps the picture on screen while the next one loads", async () => {
    let release: () => void = () => undefined;
    const slow = vi.fn(async (id: string) => {
      if (id === "evt-3") await new Promise<void>((resolve) => (release = resolve));
      const at = order.indexOf(id);
      return detail(id, { previous_id: order[at - 1] ?? null, next_id: order[at + 1] ?? null, position: at + 1 });
    });
    renderAt("/check?open=evt-2", fakeApi({ edgeEvent: slow }));
    await screen.findByText("2 of 3");
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("2 of 3")).toBeInTheDocument();
    release();
    await screen.findByText("3 of 3");
  });

  it("draws the boxes on the picture itself, not on the space around it", async () => {
    renderAt("/check?open=evt-1");
    const popup = within(await screen.findByRole("dialog"));
    await popup.findByText("56880");
    const picture = popup.getByRole("img", { name: "Vehicle at WB01 in" });
    for (const box of popup.getAllByTestId("detection-box")) expect(box.parentElement).toBe(picture.parentElement);
    expect(picture.parentElement?.parentElement).toHaveClass("self-start");
  });
});

describe("checking a capture", () => {
  const open = async (api = fakeApi({ reviewCapture: vi.fn(async () => detail()), undoCaptureReview: vi.fn(async () => detail()) }), url = "/check?open=evt-1") => {
    const view = renderAt(url, api);
    await plateIn();
    await userEvent.click(screen.getByRole("button", { name: "Check this capture" }));
    return view;
  };

  const answer = () => userEvent.keyboard("yc");

  it("starts with the device's boxes and read, and saves it as it is", async () => {
    const { api } = await open();
    await answer();
    expect(screen.getAllByTestId("box")).toHaveLength(2);
    expect(screen.getByLabelText("What does the plate say?")).toHaveValue("56880");
    await userEvent.click(screen.getByRole("button", { name: /Save and next/ }));
    const [id, body] = (api.reviewCapture as ReturnType<typeof vi.fn>).mock.calls[0] ?? [];
    expect(id).toBe("evt-1");
    expect(body).toMatchObject({ front: true, plate_text: "56880" });
    expect(body.annotations).toHaveLength(2);
  });

  it("goes to the next capture, keeping the filters, after saving", async () => {
    const api = fakeApi({ check: rows(), reviewCapture: vi.fn(async () => detail()), undoCaptureReview: vi.fn(async () => detail()) });
    await open(api, "/check?open=evt-1&view=all");
    await answer();
    await userEvent.click(screen.getByRole("button", { name: /Save and next/ }));
    await vi.waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/check?open=evt-2&view=all"));
  });

  it("closes after saving the last row of the list, and not before", async () => {
    const api = fakeApi({ check: rows(["evt-1"]), reviewCapture: vi.fn(async () => detail()), undoCaptureReview: vi.fn(async () => detail()) });
    await open(api, "/check?open=evt-1&view=all");
    await answer();
    await userEvent.click(screen.getByRole("button", { name: /Save and next/ }));
    await vi.waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(/^\/check\?view=all$/));
  });

  it("sends the typed plate, tidied", async () => {
    const { api } = await open();
    await answer();
    const field = screen.getByLabelText("What does the plate say?");
    await userEvent.clear(field);
    await userEvent.type(field, "56300 wa{Enter}");
    expect((api.reviewCapture as ReturnType<typeof vi.fn>).mock.calls[0]?.[1]).toMatchObject({ plate_text: "56300WA" });
  });

  it("will not save without a plate, until it is ticked as unreadable", async () => {
    const { api } = await open();
    await answer();
    await userEvent.clear(screen.getByLabelText("What does the plate say?"));
    const save = screen.getByRole("button", { name: /Save and next/ });
    expect(save).toBeDisabled();
    expect(screen.getByText(/Type what the plate says/)).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText("Can't read it"));
    expect(save).toBeEnabled();
    await userEvent.click(save);
    expect((api.reviewCapture as ReturnType<typeof vi.fn>).mock.calls[0]?.[1]).toMatchObject({ plate_unreadable: true });
  });

  it("starts with neither question answered and will not save until both are", async () => {
    const { api } = await open();
    const save = screen.getByRole("button", { name: /Save and next/ });
    expect(save).toBeDisabled();
    expect(screen.getByText(/Say whether this is the front of the vehicle/)).toBeInTheDocument();
    expect(screen.queryByLabelText("What does the plate say?")).not.toBeInTheDocument();
    await userEvent.keyboard("y");
    expect(save).toBeDisabled();
    expect(screen.getByText(/Say whether the vehicle is close enough/)).toBeInTheDocument();
    await userEvent.keyboard("f");
    expect(save).toBeEnabled();
    await userEvent.click(save);
    expect((api.reviewCapture as ReturnType<typeof vi.fn>).mock.calls[0]?.[1]).toMatchObject({ front: true, near_enough: false });
  });

  it("lists the five questions with what is known about each", async () => {
    await open();
    await answer();
    const table = within(screen.getByTestId("checklist"));
    expect(table.getByText("Front of the vehicle").nextSibling).toHaveTextContent("Yes");
    expect(table.getByText("Close enough to the gate").nextSibling).toHaveTextContent("Yes");
    expect(table.getByText("Plate there").nextSibling).toHaveTextContent("Yes");
    expect(table.getByText("Plate readable, digits with letters").nextSibling).toHaveTextContent("Digits only");
    expect(table.getByText("Backend confirms this trip")).toBeInTheDocument();
    await userEvent.keyboard("n");
    expect(table.queryByText("Plate there")).not.toBeInTheDocument();
  });

  it("says No with N, then what it is, and sends only that", async () => {
    const { api } = await open();
    await userEvent.keyboard("n");
    expect(screen.getByText(/kept as an example of what to ignore/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Save and next/ })).toBeDisabled();
    expect(screen.getByText(/Say what it is/)).toBeInTheDocument();
    await userEvent.keyboard("r{Enter}");
    expect((api.reviewCapture as ReturnType<typeof vi.fn>).mock.calls[0]?.[1]).toEqual({ front: false, not_front_kind: "rear" });
  });

  it("moves to the plate field after both questions when nothing is typed yet", async () => {
    await open();
    await answer();
    expect(screen.getByLabelText("What does the plate say?")).not.toHaveFocus(); // the device's read is there
  });

  it("does not take letters typed in the plate field as shortcuts", async () => {
    await open();
    await answer();
    const field = screen.getByLabelText("What does the plate say?");
    await userEvent.clear(field);
    await userEvent.type(field, "n1y");
    expect(field).toHaveValue("N1Y");
    expect(screen.queryByText(/kept as an example/)).not.toBeInTheDocument();
  });

  it("shows the hub's refusal and stays on the capture", async () => {
    await open(fakeApi({ reviewCapture: vi.fn(async () => { throw new Error("the picture has not arrived yet"); }) }));
    await answer();
    await userEvent.click(screen.getByRole("button", { name: /Save and next/ }));
    expect(await screen.findByText("the picture has not arrived yet")).toBeInTheDocument();
    expect(screen.getByTestId("where")).toHaveTextContent("/check?open=evt-1");
    expect(screen.getByRole("button", { name: /Save and next/ })).toBeEnabled();
  });

  it("an exam capture is only shown: no save, no answers, keys do nothing", async () => {
    const api = fakeApi({ edgeEvent: vi.fn(async () => detail("evt-1", { exam: true })), reviewCapture: vi.fn(async () => detail()) });
    await open(api);
    expect(screen.getByText(/Exam image: shown only/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Save and next/ })).not.toBeInTheDocument();
    await userEvent.keyboard("yc");
    expect(api.reviewCapture).not.toHaveBeenCalled();
    expect(screen.getByText("Yes (Y)").closest("button")).toHaveAttribute("aria-pressed", "false");
  });

  it("a golden capture asks before the save, and a no leaves it alone", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    const api = fakeApi({ edgeEvent: vi.fn(async () => detail("evt-1", { golden: true })), reviewCapture: vi.fn(async () => detail()) });
    await open(api);
    await answer();
    await userEvent.click(screen.getByRole("button", { name: /Save and next/ }));
    expect(ask).toHaveBeenCalledWith(expect.stringContaining("golden set"));
    expect(api.reviewCapture).not.toHaveBeenCalled();
    ask.mockRestore();
  });

  it("keys 1 and 2 pick the box to draw, and the key line is shown", async () => {
    await open();
    await userEvent.keyboard("y");
    await userEvent.keyboard("2");
    expect(screen.getByRole("button", { name: "front" })).toHaveAttribute("class", expect.stringContaining("bg-primary"));
    expect(screen.getByText(/Keys: Y front/)).toBeInTheDocument();
  });

  it("offers to undo a check that was made", async () => {
    const api = fakeApi({
      edgeEvent: vi.fn(async () => detail("evt-1", { review: { outcome: "corrected", checked_at: "2026-12-04T20:00:00Z", plate: "56300", near_enough: null, not_front_kind: null, image_id: "i", via: null } })),
      undoCaptureReview: vi.fn(async () => detail()),
    });
    await open(api);
    expect(screen.getByLabelText("What does the plate say?")).toHaveValue("56300");
    await userEvent.click(screen.getByRole("button", { name: "Undo this check" }));
    expect(api.undoCaptureReview).toHaveBeenCalledWith("evt-1");
  });

  const checked = (over = {}) =>
    detail("evt-1", { image_id: "i", review: { outcome: "right", checked_at: "2026-12-04T20:00:00Z", plate: "56880", near_enough: true, not_front_kind: null, image_id: "i", via: null }, ...over });

  it("a checked capture can be added to the golden set and taken out again", async () => {
    const setGolden = vi.fn(async (id: string, golden: boolean) => reviewImage(id, { status: "reviewed", golden }));
    await open(fakeApi({ edgeEvent: vi.fn(async () => checked()), setGolden }));
    await userEvent.click(screen.getByRole("button", { name: "Add to golden set" }));
    expect(setGolden).toHaveBeenCalledWith("i", true);
    await userEvent.click(await screen.findByRole("button", { name: "Remove from golden set" }));
    expect(setGolden).toHaveBeenLastCalledWith("i", false);
  });

  it("shows the hub's refusal when the golden set cannot change", async () => {
    const setGolden = vi.fn(async () => { throw new Error("the plate reader is in use"); });
    await open(fakeApi({ edgeEvent: vi.fn(async () => checked()), setGolden }));
    await userEvent.click(screen.getByRole("button", { name: "Add to golden set" }));
    expect(await screen.findByText("the plate reader is in use")).toBeInTheDocument();
  });

  it("offers no golden button for an unchecked capture", async () => {
    await open();
    expect(screen.queryByRole("button", { name: /golden set/ })).not.toBeInTheDocument();
  });

  it("offers no golden button on an exam picture", async () => {
    await open(fakeApi({ edgeEvent: vi.fn(async () => checked({ exam: true })) }));
    expect(screen.queryByRole("button", { name: /golden set/ })).not.toBeInTheDocument();
  });

  it("offers no golden button on a not-front", async () => {
    await open(fakeApi({ edgeEvent: vi.fn(async () => checked({ review: { outcome: "not_front", checked_at: "t", plate: null, near_enough: null, not_front_kind: "rear", image_id: "i", via: null } })) }));
    expect(screen.queryByRole("button", { name: /golden set/ })).not.toBeInTheDocument();
  });
});

describe("the vision model's suggestion", () => {
  const open = async (api = fakeApi()) => {
    const view = renderAt("/check?open=evt-1", api);
    await plateIn();
    await userEvent.click(screen.getByRole("button", { name: "Check this capture" }));
    await userEvent.keyboard("yc");
    return view;
  };
  const proposed = (over = {}) => ({ digits: "56880", letters: "KH", readable: true, confidence: 0.9, model: "m", proposed_at: "2026-12-09T10:00:00Z", ...over });

  it("asks as the check opens and shows the read with its confidence", async () => {
    const { api } = await open();
    expect(await within(screen.getByTestId("proposal")).findByText("56880KH")).toBeInTheDocument();
    expect(screen.getByTestId("proposal")).toHaveTextContent("90% sure");
    expect(api.proposePlate).toHaveBeenCalledWith("evt-1");
  });

  it("fills the plate field only when the person presses Use this", async () => {
    await open();
    const field = screen.getByLabelText("What does the plate say?");
    expect(field).toHaveValue("56880");
    await userEvent.click(await screen.findByRole("button", { name: "Use this" }));
    expect(field).toHaveValue("56880KH");
    expect(screen.queryByRole("button", { name: "Use this" })).not.toBeInTheDocument();
  });

  it("does not ask again when the capture already has a suggestion", async () => {
    const api = fakeApi({ edgeEvent: vi.fn(async () => detail("evt-1", { proposal: proposed({ digits: "56881", letters: null }) })) });
    await open(api);
    expect(within(screen.getByTestId("proposal")).getByText("56881")).toBeInTheDocument();
    expect(api.proposePlate).not.toHaveBeenCalled();
  });

  it("does not ask for a capture a person has already checked", async () => {
    const review = { outcome: "right", checked_at: "2026-12-09T10:00:00Z", plate: "56880", near_enough: null, not_front_kind: null, image_id: "i", via: null } as const;
    const api = fakeApi({ edgeEvent: vi.fn(async () => detail("evt-1", { review })) });
    renderAt("/check?open=evt-1", api);
    await plateIn();
    expect(api.proposePlate).not.toHaveBeenCalled();
  });

  it("says so when the model cannot read the plate", async () => {
    await open(fakeApi({ proposePlate: vi.fn(async () => detail("evt-1", { proposal: proposed({ readable: false, digits: null, letters: null, confidence: 0 }) })) }));
    expect(await screen.findByText("Gemini cannot read this plate.")).toBeInTheDocument();
  });

  it("shows why it failed, and the person can still type and save", async () => {
    const reviewCapture = vi.fn(async (_id: string, _body: unknown) => detail());
    const { api } = await open(fakeApi({ reviewCapture, proposePlate: vi.fn(async () => { throw new Error("the vision model answered 429"); }) }));
    expect(await screen.findByText("the vision model answered 429")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ask Gemini to read it" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Save and next/ }));
    expect(api.reviewCapture).toHaveBeenCalled();
  });
});
