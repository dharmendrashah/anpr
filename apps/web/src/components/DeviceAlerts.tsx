import { useEffect, useRef } from "react";
import { toast } from "sonner";
import { useApi } from "../ApiContext";
import { changesSince, onlineMessage, presenceOf, type Presence } from "../lib/deviceEvents";

const POLL_MS = 15000;

/** Announces gate devices coming online or going offline, on every page. Shows nothing itself. */
export function DeviceAlerts({ pollMs = POLL_MS }: { pollMs?: number }) {
  const api = useApi();
  const seen = useRef<Presence | null>(null);

  useEffect(() => {
    let cancelled = false;
    const look = async () => {
      try {
        const { items } = await api.edgeDevices();
        if (cancelled) return;
        const changes = changesSince(seen.current, items);
        seen.current = presenceOf(items);
        for (const device of changes.cameOnline) {
          const { title, lines } = onlineMessage(device);
          toast.success(title, { description: lines.join("\n"), duration: 12000, className: "whitespace-pre-line" });
        }
        for (const device of changes.wentOffline) {
          toast.warning(`${device.name || device.id} went offline`, { description: `Gate ${device.gate}`, duration: 12000 });
        }
      } catch {
        // the Gates page shows errors; a failed look here is simply tried again
      }
    };
    void look();
    const timer = setInterval(() => void look(), pollMs);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [api, pollMs]);

  return null;
}
