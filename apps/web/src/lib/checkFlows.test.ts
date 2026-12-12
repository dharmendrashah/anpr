import { describe, expect, it, vi } from "vitest";
import { ApiError, type Api } from "../api/client";
import { capture, checkItem } from "../test-utils";
import { missingFlow, newFlow, PictureGone } from "./checkFlows";

const api = (image = vi.fn()) => ({ image }) as unknown as Api;

describe("what differs between the two queues", () => {
  it("cannot answer a missing-queue item with no saved picture", async () => {
    expect(missingFlow.usable(checkItem({ image_id: null }))).toBe(false);
    await expect(missingFlow.load(api(), checkItem({ image_id: null }))).rejects.toBeInstanceOf(PictureGone);
  });

  it("turns a 404 for the saved picture into a quiet move on, and lets other failures through", async () => {
    const gone = vi.fn().mockRejectedValue(new ApiError(404, "unknown"));
    await expect(missingFlow.load(api(gone), checkItem({ image_id: "img-1" }))).rejects.toBeInstanceOf(PictureGone);
    const down = vi.fn().mockRejectedValue(new ApiError(500, "down"));
    await expect(missingFlow.load(api(down), checkItem({ image_id: "img-1" }))).rejects.toMatchObject({ status: 500 });
  });

  it("skips on 409 and 422 for the saved pictures only; a capture save has no such answer", () => {
    expect(missingFlow.skipOn).toEqual([409, 422]);
    expect(newFlow.skipOn).toEqual([]);
  });

  it("leaves a new capture out when it has no picture yet, or is an audit one", () => {
    expect(newFlow.usable(checkItem())).toBe(true);
    expect(newFlow.usable(checkItem({ image_url: null, event: capture("evt-1", { image_url: null }) }))).toBe(false);
    expect(newFlow.usable(checkItem({ blind: true }))).toBe(false);
    expect(newFlow.usable(checkItem({ event: null }))).toBe(false);
  });

  it("shows the capture's own picture without asking the hub for it", async () => {
    const loaded = await newFlow.load(api(), checkItem());
    expect(loaded.url).toBe("https://signed.example/x.jpg");
    expect(loaded.event.id).toBe("evt-1");
  });
});
