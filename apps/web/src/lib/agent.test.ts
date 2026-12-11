import { describe, expect, it } from "vitest";
import type { AgentRecord } from "../api/types.gen";
import { formatUptime, networkRows, resourceRows, softwareRows, systemRows } from "./agent";

const record = (over: Partial<AgentRecord["report"]> = {}): AgentRecord => ({
  id: "gate-01", received_at: "2026-12-11T10:00:00Z", clock_offset_s: 2.5, seen_ip: "203.0.113.9", console_seen_at: null, shell_until: null,
  report: {
    agent_version: "0.1.0", container_restarts_hour: 0, container_started_at: null, container_state: "running", cpu_load_pct: 41.6, cpu_temp_c: 52,
    disks: [{ path: "/", total_gb: 233.4, used_gb: 120.2 }], dns: ["8.8.8.8"], gate_image: "ghcr.io/x/anpr-edge:1.7.0", gateway: "172.19.22.1", gpu_load_pct: null, gpu_temp_c: null,
    hardware: "Jetson Orin Nano", hostname: "jetson-wb1", interfaces: [], kernel: "5.15", os: "Ubuntu 22.04", power_mode: null, ram_total_mb: 7600, ram_used_mb: 3800,
    reboot_required: false, rtt_ms: { hub: 42.4, camera: null }, sent_at: "2026-12-11T10:00:00Z", swap_total_mb: 0, swap_used_mb: 0, throttled: null,
    update_note: null, agent_note: null, update_state: null, uptime_s: 90061, ...over,
  },
});

describe("device readings", () => {
  it("writes uptime in the largest sensible units", () => {
    expect(formatUptime(90061)).toBe("1 d 1 h");
    expect(formatUptime(7260)).toBe("2 h 1 min");
    expect(formatUptime(300)).toBe("5 min");
    expect(formatUptime(null)).toBe("unknown");
  });

  it("shows memory with its share, and says unknown for a missing or zero total", () => {
    const rows = Object.fromEntries(resourceRows(record().report));
    expect(rows["Memory"]).toBe("3800 of 7600 MB (50%)");
    expect(rows["Swap"]).toBe("unknown");
    expect(rows["Graphics load"]).toBe("unknown");
    expect(rows["Processor load"]).toBe("42 %");
    expect(rows["Disk /"]).toBe("120 of 233 GB (51%)");
    expect(rows["Slowed down by heat or power"]).toBe("unknown");
  });

  it("lists the network with the hub's view of the address and an unreachable target", () => {
    const rows = Object.fromEntries(networkRows(record()));
    expect(rows["Address the hub sees"]).toBe("203.0.113.9");
    expect(rows["Round trip to hub"]).toBe("42 ms");
    expect(rows["Round trip to camera"]).toBe("no answer");
    expect(rows["Clock against the hub"]).toBe("+2.5 s");
  });

  it("names the system and the container", () => {
    expect(Object.fromEntries(systemRows(record().report))["System"]).toBe("Ubuntu 22.04, 5.15");
    const rows = Object.fromEntries(softwareRows(record({ update_state: "failed", update_note: "no space" }).report));
    expect(rows["Software update"]).toBe("failed: no space");
    expect(rows["Container"]).toBe("running");
  });

  it("shows an agent update that was undone, and says none otherwise", () => {
    expect(Object.fromEntries(softwareRows(record().report))["Agent update"]).toBe("none");
    const undone = record();
    undone.report.agent_note = "went back to 0.2.0: x";
    expect(Object.fromEntries(softwareRows(undone.report))["Agent update"]).toBe("went back to 0.2.0: x");
  });
});
