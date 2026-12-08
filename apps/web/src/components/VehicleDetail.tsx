import type { EventView } from "../api/types.gen";
import { HUB_CLASSES } from "../api/classes.gen";
import { barShares, formatMs, vehicleSteps, type Tone } from "../lib/edge";
import { Badge } from "@/components/ui/badge";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

const TONE_TEXT: Record<Tone, string> = {
  good: "text-emerald-700 dark:text-emerald-400",
  warn: "text-amber-700 dark:text-amber-400",
  bad: "text-destructive",
  none: "text-muted-foreground",
};
const TONE_BAR: Record<Tone, string> = {
  good: "bg-emerald-500",
  warn: "bg-amber-500",
  bad: "bg-destructive",
  none: "bg-muted-foreground/40",
};
const BOX_COLOUR = ["border-sky-400", "border-emerald-400"]; // plate, truck_front: by class id

function Picture({ event }: { event: EventView }) {
  if (!event.image_url) {
    return <div className="flex aspect-video items-center justify-center rounded-md bg-muted text-sm text-muted-foreground">Picture not received yet</div>;
  }
  return (
    <div className="relative overflow-hidden rounded-md bg-muted">
      <img src={event.image_url} alt={`Vehicle at ${event.gate}`} className="block w-full" />
      {event.detections.map((d, index) => (
        <div
          key={index}
          data-testid="detection-box"
          className={cn("pointer-events-none absolute border-2", BOX_COLOUR[d.class_id] ?? "border-white")}
          style={{
            left: `${(d.box.cx - d.box.w / 2) * 100}%`,
            top: `${(d.box.cy - d.box.h / 2) * 100}%`,
            width: `${d.box.w * 100}%`,
            height: `${d.box.h * 100}%`,
          }}
        >
          <span className="absolute -top-5 left-0 rounded bg-black/70 px-1 text-[10px] leading-4 text-white">{HUB_CLASSES[d.class_id] ?? "?"}</span>
        </div>
      ))}
    </div>
  );
}

export function VehicleDetail({ event, onClose }: { event: EventView | null; onClose: () => void }) {
  return (
    <Dialog open={event !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[92svh] overflow-y-auto sm:max-w-3xl">
        {event && <Body event={event} />}
      </DialogContent>
    </Dialog>
  );
}

function Body({ event }: { event: EventView }) {
  const steps = vehicleSteps(event);
  const shares = barShares(steps);
  const read = event.digits ? `${event.digits}${event.letters ?? ""}` : "No plate read";
  return (
    <>
      <DialogHeader>
        <DialogTitle className="flex flex-wrap items-center gap-2">
          <span className="font-mono">{read}</span>
          <Badge variant={event.decision === "read" ? "default" : "secondary"}>{event.decision === "read" ? "Read" : event.decision === "held" ? "Held for review" : "No plate"}</Badge>
        </DialogTitle>
        <DialogDescription>
          {event.gate} · {event.camera_id} · {new Date(event.captured_at).toLocaleString()}
        </DialogDescription>
      </DialogHeader>
      <Picture event={event} />
      <ol className="space-y-3" aria-label="Steps">
        {steps.map((step, index) => {
          const share = shares[index] ?? null;
          return (
            <li key={step.key} className="space-y-1" data-testid={`step-${step.key}`}>
              <div className="flex items-baseline justify-between gap-3">
                <span className="text-sm font-medium">{step.label}</span>
                <span className="font-mono text-sm tabular-nums">{formatMs(step.ms)}</span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden>
                {share !== null && <div className={cn("h-full rounded-full", TONE_BAR[step.tone])} style={{ width: `${Math.max(share * 100, 2)}%` }} />}
              </div>
              <p className={cn("text-sm", TONE_TEXT[step.tone])}>{step.result}</p>
            </li>
          );
        })}
      </ol>
      <div className="flex items-baseline justify-between gap-3 border-t pt-3" data-testid="step-total">
        <span className="text-sm font-semibold">Total</span>
        <span className="font-mono text-base font-semibold tabular-nums">{formatMs(event.timings?.total_ms)}</span>
      </div>
      <p className="text-xs text-muted-foreground">
        Total is the work on the best frame plus the backend check. It does not include the time the vehicle took to drive through.
      </p>
      {Object.keys(event.models).length > 0 && (
        <p className="break-all text-xs text-muted-foreground">
          Models: {Object.entries(event.models).map(([task, id]) => `${task} ${id}`).join(" · ")} · software {event.software_version || "unknown"}
        </p>
      )}
    </>
  );
}
