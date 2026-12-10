import { useEffect, useState } from "react";
import type { CameraRow, CameraVersion } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { cameraKey } from "../lib/cameras";

export function CopyVersion({
  from,
  version,
  onClose,
  onDone,
}: {
  from: Pick<CameraRow, "device_id" | "camera_id">;
  version: CameraVersion;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const api = useApi();
  const [others, setOthers] = useState<CameraRow[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .cameras()
      .then((page) => setOthers(page.items.filter((row) => cameraKey(row) !== cameraKey(from))))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, [api, from]);

  const toggle = (key: string) =>
    setPicked((now) => {
      const next = new Set(now);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const copy = async () => {
    const failures: string[] = [];
    for (const row of others ?? []) {
      if (!picked.has(cameraKey(row))) continue;
      try {
        await api.copyToCamera(row.device_id, row.camera_id, {
          from_device: from.device_id,
          from_camera: from.camera_id,
          from_version: version.version,
          note: "",
        });
      } catch (e) {
        failures.push(`${row.camera_id}: ${e instanceof Error ? e.message : String(e)}`);
      }
    }
    if (failures.length > 0) setError(failures.join(". "));
    else onDone(`Copied v${version.version} to ${picked.size} camera${picked.size === 1 ? "" : "s"}.`);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Copy v{version.version} to other cameras</DialogTitle>
          <DialogDescription>Each camera gets a new version with these settings. Nothing is copied until you press Copy.</DialogDescription>
        </DialogHeader>
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        {others === null && !error && <p className="text-sm text-muted-foreground">Loading the cameras</p>}
        {others?.length === 0 && <p className="text-sm text-muted-foreground">There is no other camera.</p>}
        <ul className="space-y-1">
          {others?.map((row) => (
            <li key={cameraKey(row)}>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={picked.has(cameraKey(row))} onChange={() => toggle(cameraKey(row))} />
                {row.camera_id} at {row.gate}
              </label>
            </li>
          ))}
        </ul>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={picked.size === 0} onClick={() => void copy()}>
            Copy
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
