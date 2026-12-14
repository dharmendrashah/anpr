import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Api } from "../api/client";
import { clearCaches } from "../lib/cache";
import { ROUTES } from "../routes";
import { reviewImage } from "../reviewFixtures";
import { expectPlainWords, fakeApi, renderAt } from "../test-utils";

const golden = (id: string) => reviewImage(id, { status: "reviewed", golden: true, plate_text: "1871" });

function api(items = [golden("a"), golden("b")], extra: Partial<Api> = {}): Api {
  return fakeApi({
    images: vi.fn(async () => ({ total: items.length, items })),
    imageCounts: vi.fn(async () => ({ queues: { golden: items.length }, devices: ["wb1", "wb2"] })),
    image: vi.fn(async (id: string) => ({ ...(items.find((i) => i.id === id) ?? golden(id)), previous_id: null, next_id: null, in_list: true })),
    setGolden: vi.fn(async (id: string, flag: boolean) => reviewImage(id, { status: "reviewed", golden: flag })),
    createGoldenSet: vi.fn(async () => ({ added: 4, golden_total: 12 })),
    ...extra,
  });
}

describe("Golden", () => {
  beforeEach(() => {
    sessionStorage.clear();
    clearCaches();
    vi.restoreAllMocks();
  });

  it("lists only the golden pictures and uses the links the hub signed", async () => {
    const fake = api();
    renderAt("/golden", fake);
    const rows = await screen.findAllByTestId("golden-row");
    expect(rows).toHaveLength(2);
    expect(fake.images).toHaveBeenCalledWith(expect.objectContaining({ status: "golden", limit: 25, offset: 0 }));
    expect(rows[0]?.querySelector("img")).toHaveAttribute("src", "https://x/a.jpg");
    expect(screen.getByText("2 pictures in the golden set")).toBeInTheDocument();
    expectPlainWords();
  });

  it("filters by gate and search from the address", async () => {
    const fake = api();
    renderAt("/golden?device=wb2&q=1871&page=2", fake);
    await screen.findAllByTestId("golden-row");
    expect(fake.images).toHaveBeenCalledWith(expect.objectContaining({ status: "golden", device: "wb2", q: "1871", offset: 25 }));
  });

  it("opens a picture by its address", async () => {
    renderAt("/golden?open=b", api());
    expect(await screen.findByAltText("vehicle frame")).toHaveAttribute("src", "https://x/b.jpg");
  });

  it("opens a picture when its row is clicked", async () => {
    renderAt("/golden", api());
    await userEvent.click((await screen.findAllByTestId("golden-row"))[0] as HTMLElement);
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("open=a"));
  });

  it("removes a picture from the set after a warning, and does nothing if refused", async () => {
    const fake = api();
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    renderAt("/golden", fake);
    const remove = await screen.findByRole("button", { name: "Remove a from the golden set" });
    await userEvent.click(remove);
    expect(fake.setGolden).not.toHaveBeenCalled();
    await userEvent.click(remove);
    expect(confirm).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(fake.setGolden).toHaveBeenCalledWith("a", false));
    expect(await screen.findByText("a is out of the golden set.")).toBeInTheDocument();
  });

  it("tops the set up and says what was added", async () => {
    const fake = api();
    renderAt("/golden", fake);
    await userEvent.click(await screen.findByRole("button", { name: "Add pictures" }));
    await waitFor(() => expect(fake.createGoldenSet).toHaveBeenCalledWith(300));
    expect(await screen.findByText("Added 4 pictures. The golden set now has 12.")).toBeInTheDocument();
  });

  it("shows the hub's refusal in words", async () => {
    const fake = api(undefined, { createGoldenSet: vi.fn(async () => { throw new Error("the plate reader is in use"); }) });
    renderAt("/golden", fake);
    await userEvent.click(await screen.findByRole("button", { name: "Add pictures" }));
    expect(await screen.findByText("the plate reader is in use")).toBeInTheDocument();
  });

  it("shows how each model did, with plain names", async () => {
    const metrics = { golden_version: "abcdef123456", images: 283, map50: 0.9, map50_95: 0.71, per_class_map50_95: { plate: 0.7 } };
    const fake = api(undefined, {
      modelTypes: vi.fn(async () => ({
        items: [
          { task: "plate", chosen: { id: "p", task: "plate", version: 7, metrics, ocr: null }, newest_candidate: null },
          { task: "truck_front", chosen: null, newest_candidate: null },
        ],
      })) as never,
    });
    renderAt("/golden", fake);
    const scores = (await screen.findByText("How the models did on the golden set")).closest("[data-slot='card']") as HTMLElement;
    expect(await within(scores).findByText("Chosen: v7")).toBeInTheDocument();
    expect(within(scores).getByText("Score 0.710")).toBeInTheDocument();
    expect(within(scores).getByText("283")).toBeInTheDocument();
    expect(within(scores).getAllByText("No version yet.").length).toBeGreaterThan(0);
    expectPlainWords();
  });

  it("says so when the set is empty", async () => {
    renderAt("/golden", api([]));
    expect(await screen.findByText("No pictures in the golden set.")).toBeInTheDocument();
  });

  it("is in the sidebar under Models", () => {
    const route = ROUTES.find((r) => r.path === "/golden");
    expect(route?.nav).toMatchObject({ label: "Golden set", to: "/golden", group: "Models" });
  });
});
