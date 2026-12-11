import { useEffect, useState } from "react";
import { Link, useLocation, useParams } from "react-router";
import { ArrowLeft } from "lucide-react";
import type { DeviceView, EventDetail, VideoPlan } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { CapturePicture } from "../components/CapturePicture";
import { VideoPlayer } from "../components/VideoPlayer";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { plateOf } from "../lib/captures";
import { checkLink } from "../lib/check";
import { clock } from "../lib/time";
import { useQueryState } from "../lib/urlState";

const WATCH_DEFAULTS = { at: "", nudge: "" };

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

/** The plan for a gate, camera and time; re-fetched whenever any of them change. */
function usePlan(device: string, camera: string, at: string, nudge: string) {
  const api = useApi();
  const [plan, setPlan] = useState<VideoPlan | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setPlan(null);
    setError(null);
    if (!device || !camera || !at) return;
    let current = true;
    api.videoPlan({ device, camera, at, nudge: nudge || undefined }).then(
      (found) => current && setPlan(found),
      (e: unknown) => current && setError(message(e)),
    );
    return () => {
      current = false;
    };
  }, [api, device, camera, at, nudge]);
  return { plan, error };
}

function Nudge({ device, camera, plan, nudge, onChange, onSaved }: { device: DeviceView | undefined; camera: string; plan: VideoPlan | null; nudge: string; onChange: (value: string) => void; onSaved: () => void }) {
  const api = useApi();
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const source = device?.video[camera];
  const shown = nudge !== "" ? nudge : String(plan?.nudge_seconds ?? source?.nudge_seconds ?? 0);
  const save = async () => {
    if (!device || !source) return;
    setError(null);
    try {
      await api.updateDevice(device.id, { video: { ...device.video, [camera]: { ...source, nudge_seconds: Number(shown) } } });
      setSaved(true);
      onSaved();
    } catch (e) {
      setError(message(e));
    }
  };
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <div className="space-y-1">
          <Label htmlFor="nudge">Clock nudge, seconds</Label>
          <Input id="nudge" type="number" className="w-28" value={shown} onChange={(e) => { setSaved(false); onChange(e.target.value); }} />
        </div>
        {source && (
          <Button type="button" variant="outline" disabled={saved || Number(shown) === source.nudge_seconds} onClick={() => void save()}>
            Save for this camera
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">If the video is early or late, move it. A positive number plays later footage.</p>
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}

/** The video around one capture, next to its picture. */
export function CaptureVideo() {
  const api = useApi();
  const { search } = useLocation();
  const { eventId = "" } = useParams();
  const [values, set] = useQueryState(WATCH_DEFAULTS);
  const [event, setEvent] = useState<EventDetail | null | undefined>(undefined);
  const [device, setDevice] = useState<DeviceView | undefined>();
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    api.edgeEvent(eventId).then(setEvent, (e: unknown) => {
      setEvent(null);
      setError(message(e));
    });
  }, [api, eventId]);
  useEffect(() => {
    api.edgeDevices().then((page) => setDevice(page.items.find((d) => d.id === event?.device_id)), () => undefined);
  }, [api, event?.device_id, reload]);

  const { plan, error: planError } = usePlan(event?.device_id ?? "", event?.camera_id ?? "", event?.captured_at ?? "", values.nudge);
  const back = checkLink("gate", { open: eventId });

  if (event === undefined) return <Skeleton className="h-96 w-full" />;
  if (event === null) {
    return (
      <Alert variant="destructive">
        <AlertDescription>{error ?? "This capture was not found."}</AlertDescription>
      </Alert>
    );
  }
  return (
    <div className="space-y-4">
      <Button asChild variant="ghost" size="sm" className="w-fit">
        <Link to={`${back}${search.replace(/[?&]nudge=[^&]*/, "")}`}>
          <ArrowLeft />
          Capture
        </Link>
      </Button>
      <p className="text-sm text-muted-foreground">
        <span className="font-mono text-base font-semibold text-foreground">{plateOf(event) ?? "No plate"}</span> · {event.gate} · {event.camera_id} · {clock(event.captured_at)}
      </p>
      <div className="grid gap-4 lg:grid-cols-2">
        <CapturePicture url={event.image_url} detections={[]} alt={`Vehicle at ${event.gate}`} />
        <div className="space-y-3">
          {planError && (
            <Alert variant="destructive">
              <AlertDescription>{planError}</AlertDescription>
            </Alert>
          )}
          {!plan && !planError && <Skeleton className="aspect-video w-full" />}
          {plan && <VideoPlayer plan={plan} />}
          <Nudge device={device} camera={event.camera_id} plan={plan} nudge={values.nudge} onChange={(nudge) => set({ nudge }, { replace: true })} onSaved={() => { set({ nudge: "" }); setReload((n) => n + 1); }} />
        </div>
      </div>
    </div>
  );
}

/** Any gate, camera and time. */
export function Watch() {
  const api = useApi();
  const { gate = "", camera = "" } = useParams();
  const [values, set] = useQueryState(WATCH_DEFAULTS);
  const [device, setDevice] = useState<DeviceView | undefined>();
  const [reload, setReload] = useState(0);
  useEffect(() => {
    api.edgeDevices().then((page) => setDevice(page.items.find((d) => d.id === gate)), () => undefined);
  }, [api, gate, reload]);
  const { plan, error } = usePlan(gate, camera, values.at, values.nudge);

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        {device?.gate ?? gate} · camera {camera}
      </p>
      <div className="max-w-sm space-y-1">
        <Label htmlFor="watch-at">Time (UTC), like 2026-12-09T18:20:00Z</Label>
        <Input id="watch-at" value={values.at} onChange={(e) => set({ at: e.target.value }, { replace: true })} />
      </div>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {!values.at && <p className="text-sm text-muted-foreground">Give a time to start watching.</p>}
      {values.at && !plan && !error && <Skeleton className="aspect-video max-w-3xl" />}
      {plan && (
        <div className="max-w-3xl">
          <VideoPlayer plan={plan} />
        </div>
      )}
      <Nudge device={device} camera={camera} plan={plan} nudge={values.nudge} onChange={(nudge) => set({ nudge }, { replace: true })} onSaved={() => { set({ nudge: "" }); setReload((n) => n + 1); }} />
    </div>
  );
}
