import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { device, fakeApi, renderAt, stats } from "../test-utils";

describe("gate page", () => {
  it("opens on the gate's captures, with its name and status", async () => {
    const { api } = renderAt("/gates/gate-01");
    expect(await screen.findByRole("heading", { name: "WB01 in" })).toBeInTheDocument();
    expect(screen.getByText("Online")).toBeInTheDocument();
    expect(await screen.findByText("56880")).toBeInTheDocument();
    expect((api.edgeEvents as ReturnType<typeof vi.fn>).mock.calls.at(-1)?.[0]).toMatchObject({ device: "gate-01" });
  });

  it("links the gate's captures to the analytics of that gate", async () => {
    renderAt("/gates/gate-01");
    expect(await screen.findByRole("link", { name: "See analytics for this gate" })).toHaveAttribute("href", "/captures/analytics?gate=gate-01");
  });

  it("switches tabs through the address", async () => {
    renderAt("/gates/gate-01");
    await screen.findByRole("heading", { name: "WB01 in" });
    await userEvent.click(screen.getByRole("link", { name: "Performance" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/gates/gate-01/performance");
    await userEvent.click(screen.getByRole("link", { name: "Settings" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/gates/gate-01/settings");
  });

  it("opens straight on a tab from a pasted link", async () => {
    renderAt("/gates/gate-01/settings");
    expect(await screen.findByLabelText("Gate label")).toHaveValue("WB01 in");
  });

  it("falls back to the captures for a tab name it does not know", async () => {
    renderAt("/gates/gate-01/nonsense");
    expect(await screen.findByText("56880")).toBeInTheDocument();
  });

  it("says there is no such gate and links back", async () => {
    renderAt("/gates/ghost");
    expect(await screen.findByText(/There is no gate called ghost/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the gates" })).toHaveAttribute("href", "/gates");
  });

  describe("performance tab", () => {
    it("shows the gate's figures as tables", async () => {
      renderAt("/gates/gate-01/performance");
      expect(await screen.findByText("Where the time goes")).toBeInTheDocument();
      const time = screen.getByText("Where the time goes").closest("table") as HTMLElement;
      expect(within(time).getByText("Vehicle front").nextSibling).toHaveTextContent("80 ms");
      expect(within(time).getByText("Total, slowest").nextSibling).toHaveTextContent("1.20 s");
      const backend = screen.getByText("What the backend said").closest("table") as HTMLElement;
      expect(within(backend).getByText("No vehicle found").nextSibling).toHaveTextContent("2");
    });

    it("compares the camera settings versions and warns about narrow plates", async () => {
      const narrow = stats("gate-01", { median_plate_width_px: 74, by_version: [
        { camera_id: "cam-1", settings_version: 0, events: 5, mean_ocr_confidence: 0.4, median_plate_width_px: 74, checked: 0, right: 0 },
        { camera_id: "cam-1", settings_version: null, events: 1, mean_ocr_confidence: null, median_plate_width_px: null, checked: 0, right: 0 },
      ] });
      renderAt("/gates/gate-01/performance", fakeApi({ edgeStats: vi.fn(async () => ({ hours: 24, events: 6, by_decision: {}, releases: [], devices: [narrow] })) }));
      expect(await screen.findByText("By camera settings version")).toBeInTheDocument();
      expect(screen.getByText("v0")).toBeInTheDocument();
      expect(screen.getByText("Not known")).toBeInTheDocument();
      expect(screen.getByText(/The middle plate is 74 px wide/)).toBeInTheDocument();
    });

    it("asks for the time window in the address", async () => {
      const { api } = renderAt("/gates/gate-01/performance?hours=168");
      await screen.findByText("Where the time goes");
      expect(api.edgeStats).toHaveBeenCalledWith(168);
      await userEvent.selectOptions(screen.getByLabelText("Time"), "72");
      expect(screen.getByTestId("where")).toHaveTextContent("hours=72");
    });

    it("says how many checked captures the gate had right", async () => {
      renderAt("/gates/gate-01/performance", fakeApi({ edgeStats: vi.fn(async () => ({ hours: 24, events: 10, by_decision: {}, releases: [], devices: [stats("gate-01", { checked: 4, right: 3 })] })) }));
      expect(await screen.findByText("3 of 4")).toBeInTheDocument();
    });

    it("does not claim accuracy when nothing was checked", async () => {
      renderAt("/gates/gate-01/performance", fakeApi({ edgeStats: vi.fn(async () => ({ hours: 24, events: 10, by_decision: {}, releases: [], devices: [stats("gate-01", { checked: 0, right: 0 })] })) }));
      expect(await screen.findByText("none checked")).toBeInTheDocument();
    });

    it("says so when the gate reported nothing", async () => {
      renderAt("/gates/gate-01/performance", fakeApi({ edgeStats: vi.fn(async () => ({ hours: 24, events: 0, by_decision: {}, releases: [], devices: [stats("other")] })) }));
      expect(await screen.findByText("This gate has reported nothing in this time.")).toBeInTheDocument();
    });
  });

  describe("settings tab", () => {
    it("saves where each camera keeps its video, leaving its nudge alone", async () => {
      const updateDevice = vi.fn(async () => device());
      const saved = device("gate-01", { video: { "cam-1": { folder: "wb01/172.19.22.2", nudge_seconds: 12 } } });
      renderAt("/gates/gate-01/settings", fakeApi({ updateDevice, edgeDevices: vi.fn(async () => ({ items: [saved] })) }));
      const field = await screen.findByLabelText("Video folder, cam-1");
      expect(field).toHaveValue("wb01/172.19.22.2");
      await userEvent.clear(field);
      await userEvent.type(field, " wb02/172.19.22.16 ");
      await userEvent.click(screen.getByRole("button", { name: "Save video folders" }));
      expect(updateDevice).toHaveBeenCalledWith("gate-01", { video: { "cam-1": { folder: "wb02/172.19.22.16", nudge_seconds: 12 } } });
    });

    it("saves the time zone and place, and shows today's sun times", async () => {
      const updateDevice = vi.fn(async () => device());
      const withSite = device("gate-01", {
        site: { timezone: "Asia/Muscat", latitude: 24.35, longitude: 56.71 },
        site_today: { now: "14:03", sunrise: "06:42", sunset: "17:25" },
      });
      renderAt("/gates/gate-01/settings", fakeApi({ updateDevice, edgeDevices: vi.fn(async () => ({ items: [withSite] })) }));
      expect(await screen.findByText("Sunrise 06:42, sunset 17:25, gate time now 14:03")).toBeInTheDocument();
      const latitude = screen.getByLabelText("Latitude");
      await userEvent.clear(latitude);
      await userEvent.type(latitude, "24.4");
      await userEvent.click(screen.getByRole("button", { name: "Save time zone and place" }));
      expect(updateDevice).toHaveBeenCalledWith("gate-01", { site: { timezone: "Asia/Muscat", latitude: 24.4, longitude: 56.71 } });
    });

    it("sends the zone with no place when none is given, and shows the hub's reason when it refuses", async () => {
      const updateDevice = vi.fn(async () => {
        throw new Error("'Mars/Olympus' is not a time zone name");
      });
      renderAt("/gates/gate-01/settings", fakeApi({ updateDevice }));
      await userEvent.type(await screen.findByLabelText("Time zone"), "Mars/Olympus");
      await userEvent.click(screen.getByRole("button", { name: "Save time zone and place" }));
      expect(updateDevice).toHaveBeenCalledWith("gate-01", { site: { timezone: "Mars/Olympus", latitude: null, longitude: null } });
      expect(await screen.findByText(/is not a time zone name/)).toBeInTheDocument();
    });

    it("saves the hardware controller, sending the token only when one is typed", async () => {
      const saveController = vi.fn(async () => device());
      const withController = device("gate-01", {
        controller: { enabled: true, url: "http://172.19.22.11:8080", side: "LEFT" },
        handover_status: "1871: accepted, barrier opening",
      });
      renderAt("/gates/gate-01/settings", fakeApi({ saveController, edgeDevices: vi.fn(async () => ({ items: [withController] })) }));
      expect(await screen.findByLabelText("Controller address")).toHaveValue("http://172.19.22.11:8080");
      expect(screen.getByLabelText("Controller token")).toHaveValue("");
      expect(screen.getByLabelText("Controller token")).toHaveAttribute("placeholder", "Saved. Leave empty to keep it.");
      expect(screen.getByText("1871: accepted, barrier opening")).toBeInTheDocument();
      await userEvent.selectOptions(screen.getByLabelText("Side"), "RIGHT");
      await userEvent.click(screen.getByRole("button", { name: "Save controller" }));
      expect(saveController).toHaveBeenCalledWith("gate-01", { enabled: true, url: "http://172.19.22.11:8080", side: "RIGHT", token: null });
      await userEvent.type(screen.getByLabelText("Controller token"), " new-token ");
      await userEvent.click(screen.getByRole("button", { name: "Save controller" }));
      expect(saveController).toHaveBeenLastCalledWith("gate-01", { enabled: true, url: "http://172.19.22.11:8080", side: "RIGHT", token: "new-token" });
    });

    it("starts the controller switched off with no address, and shows the hub's reason when it refuses", async () => {
      const saveController = vi.fn(async () => {
        throw new Error("give the controller token");
      });
      renderAt("/gates/gate-01/settings", fakeApi({ saveController }));
      expect(await screen.findByLabelText("Controller address")).toHaveValue("");
      expect(screen.getByRole("button", { name: "Save controller" })).toBeDisabled();
      expect(screen.getByText("None yet")).toBeInTheDocument();
      await userEvent.type(screen.getByLabelText("Controller address"), "172.19.22.11:8080");
      await userEvent.click(screen.getByRole("button", { name: "Save controller" }));
      expect(await screen.findByText("give the controller token")).toBeInTheDocument();
    });

    it("renames the gate", async () => {
      const updateDevice = vi.fn(async () => device());
      renderAt("/gates/gate-01/settings", fakeApi({ updateDevice }));
      const field = await screen.findByLabelText("Gate label");
      expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
      await userEvent.clear(field);
      await userEvent.type(field, " WB01 inbound ");
      await userEvent.click(screen.getByRole("button", { name: "Save" }));
      expect(updateDevice).toHaveBeenCalledWith("gate-01", { gate: "WB01 inbound", name: "" });
      expect(await screen.findByText("Saved.")).toBeInTheDocument();
    });

    it("will not save an empty label", async () => {
      renderAt("/gates/gate-01/settings");
      await userEvent.clear(await screen.findByLabelText("Gate label"));
      expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    });

    it("shows the facts about the gate in a table", async () => {
      renderAt("/gates/gate-01/settings");
      await screen.findByLabelText("Gate label");
      expect(screen.getByText("Software").nextSibling).toHaveTextContent("1.0.1");
      expect(screen.getByText("Model release").nextSibling).toHaveTextContent("1.2.0");
      expect(screen.getByText("plate").nextSibling).toHaveTextContent("plate-3fe877059f");
      expect(screen.getByText("Camera cam-1").nextSibling).toHaveTextContent("ok");
    });

    it("switches a gate off", async () => {
      const setDeviceEnabled = vi.fn(async () => device());
      renderAt("/gates/gate-01/settings", fakeApi({ setDeviceEnabled }));
      await userEvent.click(await screen.findByRole("button", { name: "Disable this gate" }));
      expect(setDeviceEnabled).toHaveBeenCalledWith("gate-01", false);
    });

    it("replaces the token only after a second tap, and shows the new one once", async () => {
      const rotateDeviceToken = vi.fn(async () => ({ device: device(), token: "new-token-0123456789abcdef" }));
      renderAt("/gates/gate-01/settings", fakeApi({ rotateDeviceToken }));
      await userEvent.click(await screen.findByRole("button", { name: "New token" }));
      expect(rotateDeviceToken).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole("button", { name: /Yes, the old token stops working/ }));
      expect(await screen.findByText("new-token-0123456789abcdef")).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "Done" }));
      expect(screen.queryByText("new-token-0123456789abcdef")).not.toBeInTheDocument();
    });

    it("shows the hub's reason when a change fails", async () => {
      renderAt("/gates/gate-01/settings", fakeApi({ setDeviceEnabled: vi.fn(async () => Promise.reject(new Error("unknown device"))) }));
      await userEvent.click(await screen.findByRole("button", { name: "Disable this gate" }));
      expect(await screen.findByText("unknown device")).toBeInTheDocument();
    });
  });
});
