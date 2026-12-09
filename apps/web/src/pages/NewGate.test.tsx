import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { device, fakeApi, renderAt } from "../test-utils";

describe("add a gate", () => {
  it("registers the gate and shows its token once, with the install command", async () => {
    const createDevice = vi.fn(async () => ({ device: device("gate-09"), token: "tok-abcdefghijklmnopqrstuvwxyz" }));
    renderAt("/gates/new", fakeApi({ createDevice }));
    await userEvent.type(screen.getByLabelText("Device id"), " gate-09 ");
    await userEvent.type(screen.getByLabelText("Gate label"), "WB09 out");
    await userEvent.click(screen.getByRole("button", { name: "Add gate" }));
    expect(createDevice).toHaveBeenCalledWith({ id: "gate-09", gate: "WB09 out" });
    expect(await screen.findByText("tok-abcdefghijklmnopqrstuvwxyz")).toBeInTheDocument();
    expect(screen.getByText(/install-edge.sh \| sudo bash/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/gates/gate-09");
  });

  it("catches a bad id as it is typed, before asking the hub", async () => {
    renderAt("/gates/new");
    await userEvent.type(screen.getByLabelText("Device id"), "gate 09");
    expect(screen.getByText("Use only letters, numbers, - and _ (no spaces).")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Gate label"), "WB09");
    expect(screen.getByRole("button", { name: "Add gate" })).toBeDisabled();
  });

  it("will not submit with a field empty", async () => {
    renderAt("/gates/new");
    expect(screen.getByRole("button", { name: "Add gate" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Device id"), "gate-09");
    expect(screen.getByRole("button", { name: "Add gate" })).toBeDisabled();
  });

  it("shows the hub's reason when it refuses", async () => {
    renderAt("/gates/new", fakeApi({ createDevice: vi.fn(async () => Promise.reject(new Error("device 'gate-01' already exists"))) }));
    await userEvent.type(screen.getByLabelText("Device id"), "gate-01");
    await userEvent.type(screen.getByLabelText("Gate label"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Add gate" }));
    expect(await screen.findByText("device 'gate-01' already exists")).toBeInTheDocument();
  });

  it("is found at its own address, not mistaken for a gate called new", async () => {
    renderAt("/gates/new");
    expect(screen.getByLabelText("Device id")).toBeInTheDocument();
  });
});
