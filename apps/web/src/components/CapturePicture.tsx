import { HUB_CLASSES } from "../api/classes.gen";
import type { Annotation } from "../api/types.gen";
import { cn } from "@/lib/utils";

const BOX_COLOUR = ["border-sky-400", "border-emerald-400", "border-rose-400"]; // plate, truck_front, rear_side: by class id

export function CapturePicture({ url, detections, alt }: { url: string | null; detections: Annotation[]; alt: string }) {
  if (!url) {
    return <div className="flex aspect-video items-center justify-center rounded-md bg-muted text-sm text-muted-foreground">Picture not received yet</div>;
  }
  return (
    <div className="self-start">
    <div className="relative overflow-hidden rounded-md bg-muted">
      <img src={url} alt={alt} className="block w-full" />
      {detections.map((d, index) => (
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
    </div>
  );
}
