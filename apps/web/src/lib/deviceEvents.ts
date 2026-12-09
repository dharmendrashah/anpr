import type { DeviceView } from "../api/types.gen";

export type Presence = Record<string, boolean>;

export interface Changes {
  cameOnline: DeviceView[];
  wentOffline: DeviceView[];
}

/** Devices that came online or went offline since the last look. The first look (null) is only a
 *  baseline, so opening the dashboard does not announce every gate that was already running. A
 *  disabled device counts as offline: it is turned away by the hub. */
export function changesSince(previous: Presence | null, devices: DeviceView[]): Changes {
  const changes: Changes = { cameOnline: [], wentOffline: [] };
  if (previous === null) return changes;
  for (const device of devices) {
    const now = device.online && device.enabled;
    const before = previous[device.id];
    if (now && before !== true) changes.cameOnline.push(device);
    else if (!now && before === true) changes.wentOffline.push(device);
  }
  return changes;
}

export function presenceOf(devices: DeviceView[]): Presence {
  return Object.fromEntries(devices.map((d) => [d.id, d.online && d.enabled]));
}

/** What to show in the "gate is online" message: where, which software and which models. */
export function onlineMessage(device: DeviceView): { title: string; lines: string[] } {
  const models = Object.entries(device.models).map(([task, id]) => `${task}: ${id}`);
  return {
    title: `${device.name || device.id} is online`,
    lines: [
      `Gate ${device.gate}`,
      `Software ${device.software_version ?? "unknown"}`,
      `Model release ${device.release_version ?? "none yet"}${device.up_to_date === false ? " (behind the released one)" : ""}`,
      ...models,
    ],
  };
}
