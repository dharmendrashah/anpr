import { useEffect, useState } from "react";
import { Link } from "react-router";
import { ArrowLeft, ArrowRight } from "lucide-react";
import type { EventDetail } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { CaptureCheck } from "../components/CaptureCheck";
import { CapturePicture } from "../components/CapturePicture";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { CAPTURE_DEFAULTS, MIN_PLATE_PX, DECISIONS, BACKENDS, SORTS, VIEWS, WINDOWS, OUTCOME_LABEL, percent, plateOf, reasonText, toEventQuery } from "../lib/captures";
import { formatMs, vehicleSteps, type Tone } from "../lib/edge";
import { clock } from "../lib/time";
import { oneOf, useQueryState } from "../lib/urlState";
import { cn } from "@/lib/utils";

const TONE_TEXT: Record<Tone, string> = {
  good: "text-emerald-700",
  warn: "text-amber-700",
  bad: "text-destructive",
  none: "text-muted-foreground",
};

/** The popup over the capture list. Its address is `?open=<capture id>` plus the list's filters. */
export function CaptureDialog({ openId, onOpen, onClose }: { openId: string; onOpen: (id: string) => void; onClose: () => void }) {
  return (
    <Dialog open={openId !== ""} onOpenChange={(now) => !now && onClose()}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-6xl" aria-describedby={undefined}>
        <DialogTitle className="sr-only">Capture</DialogTitle>
        <DialogDescription className="sr-only">The picture, what the gate found, and the check.</DialogDescription>
        {openId !== "" && <CaptureDetail eventId={openId} onOpen={onOpen} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function CaptureDetail({ eventId, onOpen, onClose }: { eventId: string; onOpen: (id: string) => void; onClose: () => void }) {
  const api = useApi();
  const [raw] = useQueryState(CAPTURE_DEFAULTS);
  const values = {
    ...raw,
    view: oneOf(raw.view, VIEWS, "needs-look"),
    decision: oneOf(raw.decision, DECISIONS, ""),
    backend: oneOf(raw.backend, BACKENDS, ""),
    sort: oneOf(raw.sort, SORTS, "newest"),
    hours: oneOf(raw.hours, WINDOWS.map((w) => w.hours), "168"),
  };
  const [event, setEvent] = useState<EventDetail | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);

  const filters = JSON.stringify(values);
  useEffect(() => {
    setEvent(undefined);
    api.edgeEvent(eventId, toEventQuery(values)).then(
      (found) => {
        setEvent(found);
        setError(null);
      },
      (e: unknown) => {
        setEvent(null);
        setError(e instanceof Error ? e.message : "something went wrong");
      },
    );
    // `filters` stands for every filter in the address
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, eventId, filters]);

  const go = (id: string | null) => id && onOpen(id);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) return;
      if (e.key === "ArrowLeft") go(event?.previous_id ?? null);
      if (e.key === "ArrowRight") go(event?.next_id ?? null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event, onOpen]);

  const checked = (saved: boolean) => {
    if (!saved) {
      setEvent(undefined);
      api.edgeEvent(eventId, toEventQuery(values)).then(setEvent, () => setEvent(null));
    } else if (event?.next_id) go(event.next_id);
    else onClose();
  };
  if (event === undefined) return <Skeleton className="h-96 w-full" />;
  if (event === null) {
    return (
      <div className="space-y-3">
        <Alert variant="destructive">
          <AlertDescription>{error ?? "This capture was not found."}</AlertDescription>
        </Alert>
        <Button type="button" variant="outline" size="sm" onClick={onClose}>
          Back to the captures
        </Button>
      </div>
    );
  }

  const plate = plateOf(event);
  const steps = vehicleSteps(event);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          {event.position !== null && <span className="tabular-nums">{event.position} of {event.of}</span>}
        </div>
        <div className="ml-auto mr-8 flex items-center gap-2 text-sm text-muted-foreground">
          <Button type="button" size="sm" variant="outline" disabled={!event.previous_id} onClick={() => go(event.previous_id)} aria-label="Previous capture">
            <ArrowLeft />
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={!event.next_id} onClick={() => go(event.next_id)} aria-label="Next capture">
            <ArrowRight />
          </Button>
        </div>
      </div>

      {event.image_url && (
        <div className="flex items-center gap-2">
          <Button asChild size="sm" variant="outline">
            <Link to={`/captures/${encodeURIComponent(event.id)}/video`}>Watch video</Link>
          </Button>
          <Button type="button" size="sm" variant={checking ? "default" : "outline"} aria-pressed={checking} onClick={() => setChecking(!checking)}>
            {checking ? "Stop checking" : "Check this capture"}
          </Button>
        </div>
      )}
      {checking && event.image_url ? (
        <CaptureCheck key={event.id + (event.review?.checked_at ?? "")} event={{ ...event, image_url: event.image_url }} onDone={checked} />
      ) : (
      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <CapturePicture url={event.image_url} detections={event.detections} alt={`Vehicle at ${event.gate}`} />
        <div className="space-y-4">
          <div>
            <p className="font-mono text-3xl font-semibold">{plate ?? "No plate"}</p>
            <p className="text-sm text-muted-foreground">
              {event.gate} · {event.camera_id} · {clock(event.captured_at)}
            </p>
            <div className="mt-2 flex flex-wrap gap-1">
              {event.review ? (
                <Badge variant="secondary">{OUTCOME_LABEL[event.review.outcome] ?? event.review.outcome}</Badge>
              ) : event.reasons.length === 0 ? (
                <Badge variant="outline">Looks fine</Badge>
              ) : (
                event.reasons.map((reason) => (
                  <Badge key={reason} variant="outline">
                    {reasonText(reason)}
                  </Badge>
                ))
              )}
            </div>
          </div>

          <div className="overflow-hidden rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Step</TableHead>
                  <TableHead>What it found</TableHead>
                  <TableHead className="text-right">Time</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {steps.map((step) => (
                  <TableRow key={step.key} data-testid={`step-${step.key}`}>
                    <TableCell className="font-medium">{step.label}</TableCell>
                    <TableCell className={cn("text-sm", TONE_TEXT[step.tone])}>{step.result}</TableCell>
                    <TableCell className="text-right font-mono text-xs tabular-nums">{formatMs(step.ms)}</TableCell>
                  </TableRow>
                ))}
                <TableRow data-testid="step-total">
                  <TableCell className="font-semibold">Total</TableCell>
                  <TableCell />
                  <TableCell className="text-right font-mono text-xs font-semibold tabular-nums">{formatMs(event.timings?.total_ms)}</TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </div>
          <p className="text-xs text-muted-foreground">
            Total is the work on the best frame plus the backend check. It leaves out the time the vehicle took to drive through.
            {event.ocr_confidence !== null && ` The reader was ${percent(event.ocr_confidence)} sure.`}
          </p>
          <p className="text-xs text-muted-foreground">
            {event.settings_version === null ? "Camera settings version not known for this capture." : `Camera settings v${event.settings_version}.`}
            {event.plate_width_px !== null && ` The plate was ${event.plate_width_px} px wide${event.plate_width_px < MIN_PLATE_PX ? ", which is narrow for reading letters" : ""}.`}
          </p>
          {Object.keys(event.models).length > 0 && (
            <p className="break-all text-xs text-muted-foreground">
              Models {Object.entries(event.models).map(([task, id]) => `${task} ${id}`).join(", ")}. Software {event.software_version || "unknown"}. Release {event.release_version || "unknown"}.
            </p>
          )}
        </div>
      </div>
      )}
    </div>
  );
}
