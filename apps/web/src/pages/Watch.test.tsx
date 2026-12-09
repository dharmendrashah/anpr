import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { VideoPlan } from "../api/types.gen";
import { device, fakeApi, renderAt } from "../test-utils";

const plan = (over: Partial<VideoPlan> = {}): VideoPlan => ({
  found: true,
  reason: null,
  moment: "2026-12-09T18:20:00Z",
  nudge_seconds: 0,
  seek_seconds: 90,
  files: [
    { url: "https://signed.example/a.mp4", start: "2026-12-09T18:14:15Z", end: "2026-12-09T18:20:49Z" },
    { url: "https://signed.example/b.mp4", start: "2026-12-09T18:20:49Z", end: "2026-12-09T18:30:00Z" },
  ],
  ...over,
});

describe("watching video", () => {
  it("plays the first file beside the capture and asks for this capture's gate, camera and time", async () => {
    const api = fakeApi({ videoPlan: vi.fn(async () => plan()) });
    renderAt("/captures/evt-1/video", api);
    expect(await screen.findByTestId("video")).toHaveAttribute("src", "https://signed.example/a.mp4");
    expect(api.videoPlan).toHaveBeenCalledWith(expect.objectContaining({ device: "gate-01", camera: "cam-1", nudge: undefined }));
    expect(screen.getByRole("img", { name: "Vehicle at WB01 in" })).toBeInTheDocument();
  });

  it("says so when the bucket has no video", async () => {
    const reason = "The bucket has no video for this moment.";
    renderAt("/captures/evt-1/video", fakeApi({ videoPlan: vi.fn(async () => plan({ found: false, reason, files: [] })) }));
    expect(await screen.findByText(reason)).toBeInTheDocument();
    expect(screen.queryByTestId("video")).toBeNull();
  });

  it("passes the nudge from the address to the hub and keeps it in the address", async () => {
    const api = fakeApi({ videoPlan: vi.fn(async () => plan({ nudge_seconds: 30 })) });
    renderAt("/captures/evt-1/video?nudge=30", api);
    await screen.findByTestId("video");
    expect(api.videoPlan).toHaveBeenCalledWith(expect.objectContaining({ nudge: "30" }));
    expect(screen.getByLabelText("Clock nudge, seconds")).toHaveValue(30);
  });

  it("shows a hub error in words", async () => {
    renderAt("/captures/evt-1/video", fakeApi({ videoPlan: vi.fn(async () => { throw new Error("unknown gate"); }) }));
    expect(await screen.findByText("unknown gate")).toBeInTheDocument();
  });

  it("opens any gate, camera and time from the address", async () => {
    const api = fakeApi({ videoPlan: vi.fn(async () => plan()) });
    renderAt("/watch/gate-01/cam-1?at=2026-12-09T18:20:00Z", api);
    expect(await screen.findByTestId("video")).toBeInTheDocument();
    expect(api.videoPlan).toHaveBeenCalledWith({ device: "gate-01", camera: "cam-1", at: "2026-12-09T18:20:00Z", nudge: undefined });
  });

  it("waits for a time before asking", async () => {
    const api = fakeApi({ videoPlan: vi.fn(async () => plan()) });
    renderAt("/watch/gate-01/cam-1", api);
    expect(await screen.findByText("Give a time to start watching.")).toBeInTheDocument();
    expect(api.videoPlan).not.toHaveBeenCalled();
  });

  it("saves the nudge for the camera, keeping its folder", async () => {
    const withFolder = device("gate-01", { video: { "cam-1": { folder: "wb02/172.19.22.16", nudge_seconds: 0 } } });
    const api = fakeApi({
      videoPlan: vi.fn(async () => plan()),
      edgeDevices: vi.fn(async () => ({ items: [withFolder] })),
      updateDevice: vi.fn(async () => withFolder),
    });
    renderAt("/watch/gate-01/cam-1?at=2026-12-09T18:20:00Z&nudge=45", api);
    await userEvent.click(await screen.findByRole("button", { name: "Save for this camera" }));
    expect(api.updateDevice).toHaveBeenCalledWith("gate-01", { video: { "cam-1": { folder: "wb02/172.19.22.16", nudge_seconds: 45 } } });
  });

  it("is offered from a capture", async () => {
    renderAt("/captures/evt-1");
    const link = await screen.findByRole("link", { name: "Watch video" });
    expect(link).toHaveAttribute("href", "/captures/evt-1/video");
  });
});
