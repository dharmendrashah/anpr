import type { Command, CommandBody } from "../api/types.gen";

export interface Preset {
  /** What the select shows. */
  label: string;
  body: CommandBody;
  /** Needs a second look before it is sent: it interrupts the gate. */
  confirm?: string;
}

/** The fixed jobs. The agent holds the real list; a line sent that is not on it is refused there. */
export const PRESETS: Preset[] = [
  { label: "Send a full status report", body: { kind: "action", text: "report" } },
  { label: "Disk space", body: { kind: "run", text: "df -h" } },
  { label: "Memory", body: { kind: "run", text: "free -m" } },
  { label: "How long it has been up", body: { kind: "run", text: "uptime" } },
  { label: "Containers", body: { kind: "run", text: "docker ps -a" } },
  { label: "Images", body: { kind: "run", text: "docker images" } },
  { label: "What Docker uses on disk", body: { kind: "run", text: "docker system df" } },
  { label: "Gate software log (last 200 lines)", body: { kind: "run", text: "docker logs --tail 200 anpr-edge-edge-1" } },
  { label: "Agent log (last 200 lines)", body: { kind: "run", text: "journalctl -u anpr-agent -n 200 --no-pager" } },
  { label: "Kernel log (last 100 lines)", body: { kind: "run", text: "journalctl -k -n 100 --no-pager" } },
  { label: "Network addresses", body: { kind: "run", text: "ip -br addr" } },
  { label: "Graphics card", body: { kind: "run", text: "nvidia-smi" } },
  { label: "Power mode (Jetson)", body: { kind: "run", text: "nvpmodel -q" } },
  { label: "What is using the processor", body: { kind: "run", text: "top -b -n 1" } },
  { label: "What each container uses", body: { kind: "run", text: "docker stats --no-stream" } },
  { label: "Remove old gate images", body: { kind: "action", text: "clean_images" } },
  { label: "Update the agent to the version the hub serves", body: { kind: "action", text: "update_agent" } },
  {
    label: "Restart the gate software",
    body: { kind: "action", text: "restart_gate" },
    confirm: "Restart the gate software? Vehicles that pass in the next minute may be missed.",
  },
  {
    label: "Reboot the machine",
    body: { kind: "action", text: "reboot" },
    confirm: "Reboot the whole machine? The gate is down for a few minutes.",
  },
];

const STATUS_LABEL: Record<Command["status"], string> = {
  queued: "Waiting for the gate",
  running: "Running",
  done: "Done",
  failed: "Failed",
  expired: "Not picked up",
  cancelled: "Cancelled",
};

export function statusLabel(status: Command["status"]): string {
  return STATUS_LABEL[status];
}

export function isOpen(command: Command): boolean {
  return command.status === "queued" || command.status === "running";
}

/** What the owner asked for, in words: the preset's name if there is one, else the line itself. */
export function describe(command: Command): string {
  if (command.kind === "shell") return `Shell: ${command.text}`;
  const preset = PRESETS.find((p) => p.body.kind === command.kind && p.body.text === command.text);
  return preset?.label ?? command.text;
}
