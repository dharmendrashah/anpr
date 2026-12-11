import type { AgentRecord, AgentReport, Health } from "../api/types.gen";

export type Rows = [string, string][];

export const HEALTH_LABEL: Record<Health["status"], string> = { green: "Healthy", amber: "Needs attention", red: "Down or wrong" };

export function formatUptime(seconds: number | null): string {
  if (seconds === null) return "unknown";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days} d ${hours} h`;
  if (hours > 0) return `${hours} h ${minutes} min`;
  return `${minutes} min`;
}

function usage(used: number | null, total: number | null, unit: string): string {
  if (used === null || total === null || total === 0) return "unknown";
  return `${Math.round(used)} of ${Math.round(total)} ${unit} (${Math.round((100 * used) / total)}%)`;
}

const number = (value: number | null, unit: string): string => (value === null ? "unknown" : `${Math.round(value)} ${unit}`);

export function systemRows(report: AgentReport): Rows {
  return [
    ["Name", report.hostname || "unknown"],
    ["Hardware", report.hardware || "unknown"],
    ["Power mode", report.power_mode ?? "unknown"],
    ["System", [report.os, report.kernel].filter(Boolean).join(", ") || "unknown"],
    ["Up for", formatUptime(report.uptime_s)],
    ["Reboot needed", report.reboot_required ? "yes" : "no"],
    ["Agent version", report.agent_version],
  ];
}

export function networkRows(record: AgentRecord): Rows {
  const { report } = record;
  const rtt = Object.entries(report.rtt_ms).map(([target, ms]): [string, string] => [`Round trip to ${target}`, ms === null ? "no answer" : `${Math.round(ms)} ms`]);
  return [
    ["Address the hub sees", record.seen_ip ?? "unknown"],
    ["Gateway", report.gateway ?? "unknown"],
    ["DNS", report.dns.join(", ") || "unknown"],
    ...rtt,
    ["Clock against the hub", `${record.clock_offset_s > 0 ? "+" : ""}${record.clock_offset_s} s`],
  ];
}

export function resourceRows(report: AgentReport): Rows {
  return [
    ["Memory", usage(report.ram_used_mb, report.ram_total_mb, "MB")],
    ["Swap", usage(report.swap_used_mb, report.swap_total_mb, "MB")],
    ...report.disks.map((disk): [string, string] => [`Disk ${disk.path}`, usage(disk.used_gb, disk.total_gb, "GB")]),
    ["Processor load", number(report.cpu_load_pct, "%")],
    ["Graphics load", number(report.gpu_load_pct, "%")],
    ["Processor temperature", number(report.cpu_temp_c, "C")],
    ["Graphics temperature", number(report.gpu_temp_c, "C")],
    ["Slowed down by heat or power", report.throttled === null ? "unknown" : report.throttled ? "yes" : "no"],
  ];
}

export function softwareRows(report: AgentReport): Rows {
  return [
    ["Gate image", report.gate_image ?? "unknown"],
    ["Container", report.container_state ?? "unknown"],
    ["Container started", report.container_started_at ?? "unknown"],
    ["Restarts in the last hour", String(report.container_restarts_hour)],
    ["Software update", [report.update_state, report.update_note].filter(Boolean).join(": ") || "none"],
    ["Agent update", report.agent_note ?? "none"],
  ];
}
