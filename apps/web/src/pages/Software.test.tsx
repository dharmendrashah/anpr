import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { fakeApi, renderAt, softwareView } from "../test-utils";

describe("Software page", () => {
  it("lists the versions with the stable one marked, and each gate's running version", async () => {
    renderAt("/software");
    const row = (await screen.findByText("veto only")).closest("tr")!;
    expect(within(row).getByRole("button", { name: "Mark 1.7.0 stable" })).toBeInTheDocument();
    const stable = screen.getByText("last good").closest("tr")!;
    expect(within(stable).getByText("Stable")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Version for gate-01" })).toHaveValue("");
    expect(screen.getByText("Up to date")).toBeInTheDocument();
  });

  it("moves no gate until Save is pressed", async () => {
    const setUpdateTarget = vi.fn(async () => softwareView());
    renderAt("/software", fakeApi({ setUpdateTarget }));
    const select = await screen.findByRole("combobox", { name: "Version for gate-01" });
    const save = screen.getByRole("button", { name: "Save for gate-01" });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(select, "1.7.0");
    expect(setUpdateTarget).not.toHaveBeenCalled();
    await userEvent.click(save);
    expect(setUpdateTarget).toHaveBeenCalledWith("gate-01", { target: "1.7.0", follow_stable: false });
  });

  it("can set a gate to follow stable", async () => {
    const setUpdateTarget = vi.fn(async () => softwareView());
    renderAt("/software", fakeApi({ setUpdateTarget }));
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Version for gate-01" }), "follow-stable");
    await userEvent.click(screen.getByRole("button", { name: "Save for gate-01" }));
    expect(setUpdateTarget).toHaveBeenCalledWith("gate-01", { target: null, follow_stable: true });
  });

  it("marks a version stable", async () => {
    const markSoftwareStable = vi.fn(async () => softwareView());
    renderAt("/software", fakeApi({ markSoftwareStable }));
    await userEvent.click(await screen.findByRole("button", { name: "Mark 1.7.0 stable" }));
    expect(markSoftwareStable).toHaveBeenCalledWith("1.7.0");
  });

  it("publishes a version, refuses a bad or repeated one, and clears the form", async () => {
    const publishSoftware = vi.fn(async () => softwareView());
    renderAt("/software", fakeApi({ publishSoftware }));
    const input = await screen.findByLabelText("Version to publish");
    const button = screen.getByRole("button", { name: "Publish version" });
    await userEvent.type(input, "1.7");
    expect(screen.getByText("Use three numbers such as 1.7.0")).toBeInTheDocument();
    expect(button).toBeDisabled();
    await userEvent.clear(input);
    await userEvent.type(input, "1.7.0");
    expect(screen.getByText("1.7.0 is already published")).toBeInTheDocument();
    await userEvent.clear(input);
    await userEvent.type(input, "1.8.0");
    await userEvent.type(screen.getByLabelText("Note"), "new");
    await userEvent.click(button);
    expect(publishSoftware).toHaveBeenCalledWith({ version: "1.8.0", note: "new" });
    expect(input).toHaveValue("");
  });

  it("shows a failed update and why", async () => {
    const view = softwareView({ gates: [{ device_id: "gate-01", running: "1.6.0", target: "1.7.0", follow_stable: false, effective: "1.7.0", update_state: "rolled_back", update_note: "queue grew" }] });
    renderAt("/software", fakeApi({ software: vi.fn(async () => view) }));
    expect(await screen.findByText("Rolled back")).toBeInTheDocument();
    expect(screen.getByText("queue grew")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Version for gate-01" })).toHaveValue("1.7.0");
  });

  it("says so when the software call fails", async () => {
    renderAt("/software", fakeApi({ software: vi.fn(async () => Promise.reject(new Error("no software"))) }));
    expect(await screen.findByText("no software")).toBeInTheDocument();
  });
});
