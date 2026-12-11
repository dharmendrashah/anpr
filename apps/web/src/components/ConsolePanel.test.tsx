import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Command } from "../api/types.gen";
import { fakeApi, renderAt } from "../test-utils";

const command = (over: Partial<Command> = {}): Command => ({
  id: "c1", device_id: "gate-01", kind: "run", text: "df -h", status: "done",
  created_at: "2026-12-11T10:00:00Z", started_at: "2026-12-11T10:00:02Z", finished_at: "2026-12-11T10:00:03Z",
  exit_code: 0, output: "Filesystem  Size\n/dev/root  58G", not_after: null, signature: null, ...over,
});

afterEach(() => vi.restoreAllMocks());

describe("console tab", () => {
  it("is a tab of the gate page, reachable by address", async () => {
    renderAt("/gates/gate-01/console");
    expect(await screen.findByRole("heading", { name: "Console" })).toBeInTheDocument();
    expect(await screen.findByText("Nothing has been sent to this gate yet.")).toBeInTheDocument();
  });

  it("sends the chosen job and opens its answer", async () => {
    const queueCommand = vi.fn(async () => command({ id: "c2", status: "queued", output: "", exit_code: null }));
    renderAt("/gates/gate-01/console", fakeApi({ queueCommand }));
    await screen.findByRole("heading", { name: "Console" });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "What to do" }), "Disk space");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(queueCommand).toHaveBeenCalledWith("gate-01", { kind: "run", text: "df -h" });
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("?open=c2"));
  });

  it("lists the history in a table with plain words, and shows the output in a popup", async () => {
    const commands = vi.fn(async () => ({ items: [command()], shell_available: false, shell_until: null }));
    renderAt("/gates/gate-01/console", fakeApi({ commands }));
    const row = (await screen.findByRole("cell", { name: "Disk space" })).closest("tr")!;
    expect(within(row).getByText("Done")).toBeInTheDocument();
    await userEvent.click(within(row).getByRole("button", { name: "Show the output of Disk space" }));
    expect(await screen.findByText(/58G/)).toBeInTheDocument();
    expect(screen.getByText(/exit code 0/)).toBeInTheDocument();
  });

  it("opens the popup straight from a pasted link, even for a command not in the latest list", async () => {
    const command_ = vi.fn(async () => command({ id: "old", output: "from long ago" }));
    renderAt("/gates/gate-01/console?open=old", fakeApi({ command: command_ }));
    expect(await screen.findByText("from long ago")).toBeInTheDocument();
    expect(command_).toHaveBeenCalledWith("gate-01", "old");
  });

  it("says so when the link names a command that does not exist", async () => {
    renderAt("/gates/gate-01/console?open=nope", fakeApi({ command: vi.fn(async () => { throw new Error("404"); }) }));
    expect(await screen.findByText("There is no such command for this gate.")).toBeInTheDocument();
  });

  it("allows one job at a time and can cancel one that is waiting", async () => {
    const waiting = command({ id: "c3", status: "queued", output: "", exit_code: null });
    const cancelCommand = vi.fn(async () => command({ id: "c3", status: "cancelled" }));
    renderAt("/gates/gate-01/console", fakeApi({ commands: vi.fn(async () => ({ items: [waiting], shell_available: false, shell_until: null })), cancelCommand }));
    expect(await screen.findByText("Wait for the current job to finish.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Cancel Disk space" }));
    expect(cancelCommand).toHaveBeenCalledWith("gate-01", "c3");
  });

  it("asks before a job that interrupts the gate, and sends nothing if the answer is no", async () => {
    const queueCommand = vi.fn(async () => command());
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    renderAt("/gates/gate-01/console", fakeApi({ queueCommand }));
    await screen.findByRole("heading", { name: "Console" });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "What to do" }), "Reboot the machine");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(ask).toHaveBeenCalled();
    expect(queueCommand).not.toHaveBeenCalled();
    ask.mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(queueCommand).toHaveBeenCalledWith("gate-01", { kind: "action", text: "reboot" });
  });

  it("shows the hub's refusal", async () => {
    const queueCommand = vi.fn(async () => { throw new Error("the gate is busy with command c9"); });
    renderAt("/gates/gate-01/console", fakeApi({ queueCommand }));
    await screen.findByRole("heading", { name: "Console" });
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("the gate is busy with command c9")).toBeInTheDocument();
  });

  describe("free shell", () => {
    const page = (over: object = {}) => ({ items: [], shell_available: true, shell_until: null, ...over });

    it("is not offered when the hub cannot sign", async () => {
      renderAt("/gates/gate-01/console");
      await screen.findByRole("heading", { name: "Console" });
      expect(screen.queryByText("Free shell")).not.toBeInTheDocument();
    });

    it("is turned on only after the gate's name is typed", async () => {
      const armShell = vi.fn(async () => ({ shell_until: "2026-12-11T10:30:00Z" }));
      renderAt("/gates/gate-01/console", fakeApi({ commands: vi.fn(async () => page()), armShell }));
      const turnOn = await screen.findByRole("button", { name: "Turn on for 30 minutes" });
      expect(turnOn).toBeDisabled();
      expect(screen.queryByLabelText("Line to run")).not.toBeInTheDocument();
      await userEvent.type(screen.getByLabelText("Gate name to confirm"), "gate-01");
      await userEvent.click(turnOn);
      expect(armShell).toHaveBeenCalledWith("gate-01", { confirm: "gate-01", minutes: 30 });
    });

    it("sends a line while on, and can be turned off", async () => {
      const queueCommand = vi.fn(async () => command({ id: "c7", kind: "shell", text: "ls /", status: "queued", output: "", exit_code: null }));
      const commands = vi.fn(async () => page({ shell_until: "2026-12-11T10:30:00Z" }));
      renderAt("/gates/gate-01/console", fakeApi({ commands, queueCommand }));
      await userEvent.type(await screen.findByLabelText("Line to run"), "ls /");
      await userEvent.click(screen.getByRole("button", { name: "Run line" }));
      expect(queueCommand).toHaveBeenCalledWith("gate-01", { kind: "shell", text: "ls /" });
    });

    it("can be turned off again", async () => {
      const armShell = vi.fn(async () => ({ shell_until: null }));
      const commands = vi.fn(async () => page({ shell_until: "2026-12-11T10:30:00Z" }));
      renderAt("/gates/gate-01/console", fakeApi({ commands, armShell }));
      await userEvent.click(await screen.findByRole("button", { name: "Turn off" }));
      expect(armShell).toHaveBeenCalledWith("gate-01", { confirm: "gate-01", minutes: 0 });
    });

    it("limits a line to 500 characters", async () => {
      const commands = vi.fn(async () => page({ shell_until: "2026-12-11T10:30:00Z" }));
      renderAt("/gates/gate-01/console", fakeApi({ commands }));
      expect(await screen.findByLabelText("Line to run")).toHaveAttribute("maxlength", "500");
    });
  });
});
