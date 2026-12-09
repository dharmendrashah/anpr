import type { DeviceStats, DeviceView } from "../api/types.gen";

export interface FleetRow {
  device: DeviceView;
  stats: DeviceStats | null;
  status: "online" | "offline" | "disabled";
  cameraProblems: string[];
  readShare: number | null;
}

export function fleetRows(devices: DeviceView[], stats: DeviceStats[]): FleetRow[] {
  const byId = new Map(stats.map((s) => [s.device_id, s]));
  return devices.map((device) => {
    const row = byId.get(device.id) ?? null;
    return {
      device,
      stats: row,
      status: !device.enabled ? "disabled" : device.online ? "online" : "offline",
      cameraProblems: Object.entries(device.camera_status).filter(([, status]) => status !== "ok").map(([camera, status]) => `${camera}: ${status}`),
      readShare: row && row.events > 0 ? row.read / row.events : null,
    };
  });
}

export interface FleetSummary {
  gates: number;
  online: number;
  needsLook: number;
}

export function summarise(rows: FleetRow[]): FleetSummary {
  return {
    gates: rows.length,
    online: rows.filter((r) => r.status === "online").length,
    needsLook: rows.reduce((total, r) => total + (r.stats?.needs_look ?? 0), 0),
  };
}

/** Gates with something to deal with come first: offline, then the ones with most to look at. */
export function byAttention(rows: FleetRow[]): FleetRow[] {
  const rank = (row: FleetRow) => (row.status === "online" ? 1 : 0);
  return [...rows].sort((a, b) => rank(a) - rank(b) || (b.stats?.needs_look ?? 0) - (a.stats?.needs_look ?? 0) || a.device.id.localeCompare(b.device.id));
}
