import { useEffect, useRef, useState } from "react";
import type { VideoPlan } from "../api/types.gen";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { clock } from "../lib/time";

/** Plays the files of a plan one after the other, starting `seek_seconds` into the first. */
export function VideoPlayer({ plan }: { plan: VideoPlan }) {
  const video = useRef<HTMLVideoElement>(null);
  const [index, setIndex] = useState(0);
  const first = plan.files[0]?.url;

  useEffect(() => setIndex(0), [first, plan.seek_seconds]);

  if (!plan.found || plan.files.length === 0) {
    return (
      <Alert role="status">
        <AlertDescription>{plan.reason ?? "There is no video for this moment."}</AlertDescription>
      </Alert>
    );
  }
  const file = plan.files[Math.min(index, plan.files.length - 1)]!;
  return (
    <div className="space-y-2">
      <video
        key={file.url}
        ref={video}
        src={file.url}
        controls
        autoPlay
        playsInline
        className="w-full rounded-md bg-black"
        data-testid="video"
        onLoadedMetadata={() => {
          if (index === 0 && video.current) video.current.currentTime = plan.seek_seconds;
        }}
        onEnded={() => setIndex((i) => (i + 1 < plan.files.length ? i + 1 : i))}
      />
      <p className="text-xs text-muted-foreground tabular-nums">
        File {index + 1} of {plan.files.length}, recorded {clock(file.start)} to {clock(file.end)}
      </p>
    </div>
  );
}
