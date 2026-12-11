import { useEffect, useState } from "react";
import { ApiError } from "../api/client";
import type { EventView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { retryOnce429 } from "./retry";

/** The gate capture a training picture came from. `none` and `gone` both mean "check the picture alone". */
export type CaptureState =
  | { kind: "none" }
  | { kind: "loading" }
  | { kind: "gone" }
  | { kind: "failed"; message: string }
  | { kind: "ready"; event: EventView };

/**
 * Reads the capture with the light single read (no list is scanned). A missing capture (404) is
 * treated as no capture. Any other failure is reported, and the caller must not save: an image-only
 * save would leave the capture unchecked.
 */
export function useCapture(eventId: string | null, retry = 0): CaptureState {
  const api = useApi();
  const [state, setState] = useState<{ id: string; value: CaptureState } | null>(null);
  useEffect(() => {
    if (eventId === null) return;
    let live = true;
    setState(null);
    retryOnce429(() => api.edgeEvent(eventId, { neighbours: "0" })).then(
      (event) => live && setState({ id: eventId, value: { kind: "ready", event } }),
      (e: unknown) => {
        if (!live) return;
        const value: CaptureState =
          e instanceof ApiError && e.status === 404 ? { kind: "gone" } : { kind: "failed", message: e instanceof Error ? e.message : "could not read the capture" };
        setState({ id: eventId, value });
      },
    );
    return () => {
      live = false;
    };
  }, [api, eventId, retry]);
  if (eventId === null) return { kind: "none" };
  return state !== null && state.id === eventId ? state.value : { kind: "loading" };
}
