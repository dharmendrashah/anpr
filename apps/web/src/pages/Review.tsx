import { useCallback, useEffect, useState } from "react";
import { HUB_CLASSES } from "../api/classes.gen";
import { canAccept, isRearOnly, plateIsDecided, plateToShow, truckFrontCount, type PlateEntry } from "../lib/review";
import { PlateZoom } from "../components/PlateZoom";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { ImageView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { BoxEditor, colorOf, type EditableBox } from "../components/BoxEditor";
import { isDoubtful, startingBoxes, toReviewBody } from "../lib/review";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Ban, Check, SkipForward, Star, Trash2, Undo2, Undo } from "lucide-react";
import { oneOf, useQueryState } from "../lib/urlState";
import { PaceStats } from "../components/PaceStats";
import { reviewTimer } from "../lib/reviewTimer";

const QUEUES = [
  { value: "proposed", label: "To review (least sure first)" },
  { value: "audit", label: "AI audit" },
  { value: "new", label: "No proposals" },
  { value: "needs_plate", label: "Reviewed, plate number missing" },
  { value: "reviewed", label: "Reviewed (newest first)" },
  { value: "golden", label: "Golden set" },
  { value: "auto_accepted", label: "Auto-accepted" },
  { value: "unusable", label: "Rejected (no vehicle front)" },
] as const;

const PAGE = 20;
const REVIEW_DEFAULTS = { queue: "proposed" };
const HISTORY = 30; // how many decisions of this session can be stepped back through

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

export function Review() {
  const api = useApi();
  // which queue is open lives in the address, so a link opens the same queue
  const [query, setQuery] = useQueryState(REVIEW_DEFAULTS);
  const queue = oneOf(query.queue, QUEUES.map((q) => q.value), "proposed") as string;
  const setQueue = (next: string) => setQuery({ queue: next });
  const [images, setImages] = useState<ImageView[]>([]);
  const [total, setTotal] = useState(0);
  // Edits belong to one image. Keying them by id means an image never shows another one's boxes,
  // not even for a single render (a key press in that moment would save the wrong labels).
  const [draft, setDraft] = useState<{ id: string; boxes: EditableBox[]; selected: number | null } | null>(null);
  const [drawClass, setDrawClass] = useState(0);
  // What is typed for the plate belongs to one image, so it is keyed by id like the boxes.
  const [typed, setTyped] = useState<{ id: string; entry: PlateEntry } | null>(null);
  const [history, setHistory] = useState<ImageView[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [, setPaceTick] = useState(0); // the stopwatch lives outside React; this redraws its numbers

  const current = images[0];
  const editing = current && draft?.id === current.id ? draft : null;
  const boxes = editing?.boxes ?? (current ? startingBoxes(current) : []);
  const selected = editing?.selected ?? null;
  const setBoxes = useCallback(
    (next: EditableBox[]) => current && setDraft((d) => ({ id: current.id, selected: d?.id === current.id ? d.selected : null, boxes: next })),
    [current],
  );
  const setSelected = useCallback(
    (index: number | null) => current && setDraft((d) => ({ id: current.id, boxes: d?.id === current.id ? d.boxes : startingBoxes(current), selected: index })),
    [current],
  );

  const plate: PlateEntry =
    current && typed?.id === current.id
      ? typed.entry
      : {
          // what the person saved before, else what the device read (a starting point only)
          text: current?.plate_text ?? current?.suggested_plate ?? "",
          unreadable: current?.plate_unreadable ?? false,
        };
  const setPlate = (entry: PlateEntry) => current && setTyped({ id: current.id, entry });
  const plateDecided = plateIsDecided(plate);
  const shownPlate = plateToShow(boxes, selected);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const page = await api.images({ status: queue, limit: PAGE });
      setImages(page.items);
      setTotal(page.total);
    } catch (e) {
      setError(message(e));
    } finally {
      setLoading(false);
    }
  }, [api, queue]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => () => reviewTimer.abandon(), []); // leaving the page ends any running image

  const finish = useCallback(
    async (unusable: boolean) => {
      if (!current || busy) return;
      if (!unusable && !canAccept(boxes, plate)) return; // the screen says why
      // Exam and audit images, and rejects, are not typing samples.
      const timed = !unusable && !current.exam && !current.audit_pending && queue !== "audit";
      const ticket = timed ? reviewTimer.stop(current.id) : null;
      if (!timed) reviewTimer.abandon();
      setBusy(true);
      setError(null);
      try {
        const saved = await api.review(current.id, toReviewBody(boxes, unusable, plate));
        reviewTimer.commit(queue, ticket, window.innerWidth);
        const rest = images.slice(1);
        setHistory((h) => [saved, ...h.filter((i) => i.id !== saved.id)].slice(0, HISTORY));
        // in the "reviewed" queue the image stays; elsewhere it leaves the queue
        setImages(queue === "reviewed" ? [...rest, saved] : rest);
        setTotal((n) => (queue === "reviewed" ? n : n - 1));
        if (rest.length === 0 && queue !== "reviewed") void load();
      } catch (e) {
        setError(message(e));
      } finally {
        setBusy(false);
      }
    },
    [api, boxes, busy, current, images, load, plate, queue],
  );

  const goBack = useCallback(() => {
    const [last, ...older] = history;
    if (!last || busy) return;
    reviewTimer.abandon();
    setHistory(older);
    setDraft(null); // start from what was saved, not from an old edit
    setImages((list) => [last, ...list.filter((i) => i.id !== last.id)]);
    setTotal((n) => (queue === "reviewed" ? n : n + 1));
  }, [busy, history, queue]);

  const sendBack = useCallback(async () => {
    if (!current || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.reopen(current.id);
      reviewTimer.abandon();
      setHistory((h) => h.filter((i) => i.id !== current.id));
      setDraft(null);
      setImages((list) => list.slice(1));
      setTotal((n) => (queue === "proposed" ? n : Math.max(0, n - 1)));
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }, [api, busy, current, queue]);

  const skip = useCallback(() => {
    reviewTimer.abandon();
    setImages((list) => (list.length > 1 ? [...list.slice(1), ...list.slice(0, 1)] : list));
  }, []);

  const removeSelected = useCallback(() => {
    if (selected === null) return;
    setDraft({ id: current?.id ?? "", boxes: boxes.filter((_, i) => i !== selected), selected: null });
  }, [boxes, current, selected]);

  const fronts = truckFrontCount(boxes);
  const rearOnly = isRearOnly(boxes);
  const frontMissing = fronts === 0 && !rearOnly;
  const tooManyFronts = fronts > 1;
  const doubtful = boxes.filter((box) => isDoubtful(box, boxes)).length;
  const removeDoubtful = useCallback(() => {
    setDraft({ id: current?.id ?? "", boxes: boxes.filter((box) => !isDoubtful(box, boxes)), selected: null });
  }, [boxes, current]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) return;
      if (event.key === "Enter") void finish(false);
      else if (event.key === "Delete" || event.key === "Backspace") removeSelected();
      else if (event.key === "s") skip();
      else if (event.key === "b") goBack();
      else if (event.key === "u") void finish(true);
      else if (/^[1-9]$/.test(event.key) && Number(event.key) <= HUB_CLASSES.length) setDrawClass(Number(event.key) - 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [finish, goBack, removeSelected, skip]);

  const toggleGolden = async () => {
    if (!current) return;
    try {
      const updated = await api.setGolden(current.id, !current.golden);
      setImages((list) => list.map((image, i) => (i === 0 ? updated : image)));
    } catch (e) {
      setError(message(e));
    }
  };

  const nativeSelect =
    "h-10 w-full rounded-md border border-input bg-background px-3 text-sm shadow-xs outline-none focus-visible:ring-2 focus-visible:ring-ring";

  return (
    <div className="flex flex-col gap-4 pb-24 lg:pb-0">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">Review images</h2>
          <p className="text-sm text-muted-foreground">
            Check the boxes the AI drew. Fix them if needed, then accept.
          </p>
        </div>
        <label className="block w-full text-sm sm:w-72">
          <span className="mb-1 block font-medium">Queue</span>
          <select className={nativeSelect} value={queue} onChange={(e) => setQueue(e.target.value)}>
            {QUEUES.map((q) => (
              <option key={q.value} value={q.value}>
                {q.label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <PaceStats
        stats={reviewTimer.stats(queue)}
        onReset={() => {
          reviewTimer.reset(queue);
          setPaceTick((n) => n + 1);
        }}
      />

      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <Card className="overflow-hidden py-0">
          {current ? (
            <BoxEditor
              imageUrl={current.url}
              boxes={boxes}
              selected={selected}
              drawClass={drawClass}
              onChange={setBoxes}
              onSelect={setSelected}
              onLoad={() => {
                reviewTimer.imageLoaded(current.id, queue);
                setPaceTick((n) => n + 1);
              }}
            />
          ) : loading ? (
            <Skeleton className="aspect-video w-full" />
          ) : (
            <CardContent className="py-16 text-center text-muted-foreground">
              Nothing in this queue.
            </CardContent>
          )}
        </Card>

        <div className="flex flex-col gap-4">
          <Card className="order-3">
            <CardHeader>
              <CardTitle className="text-base">This queue</CardTitle>
              <CardDescription>{total} images in this queue</CardDescription>
            </CardHeader>
            {current && (
              <CardContent className="space-y-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="secondary">{current.device}</Badge>
                  <Badge variant="outline">{current.status.replace("_", " ")}</Badge>
                  {current.golden && <Badge>golden</Badge>}
                </div>
                <p className="break-all font-mono text-xs text-muted-foreground">{current.id}</p>
                {current.reviewed_at && (
                  <p className="text-xs text-muted-foreground">
                    Last decision {new Date(current.reviewed_at).toLocaleString()}
                  </p>
                )}
              </CardContent>
            )}
          </Card>

          {current && (
            <Card className="order-1">
              <CardHeader>
                <CardTitle className="text-base">Plate number</CardTitle>
                <CardDescription>Type what is written on the plate, digits then letters.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                {shownPlate ? (
                  <PlateZoom
                    imageUrl={current.url}
                    imageWidth={current.width}
                    imageHeight={current.height}
                    rect={shownPlate.rect}
                  />
                ) : (
                  <p className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">
                    No plate box on this image. Draw one to see it enlarged.
                  </p>
                )}
                <div className="space-y-2">
                  <Label htmlFor="plate-number">Plate number</Label>
                  <Input
                    id="plate-number"
                    value={plate.unreadable ? "" : plate.text}
                    disabled={plate.unreadable}
                    onChange={(e) => setPlate({ text: e.target.value.toUpperCase(), unreadable: false })}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void finish(false);
                    }}
                    placeholder="for example 1871 or 283KH"
                    inputMode="text"
                    autoCapitalize="characters"
                    autoComplete="off"
                    spellCheck={false}
                    className="h-12 font-mono text-xl tracking-widest"
                    aria-invalid={!plate.unreadable && plate.text !== "" && !plateDecided}
                  />
                  {current.suggested_plate && !plate.unreadable && plate.text !== current.suggested_plate && (
                    <button
                      type="button"
                      className="text-xs text-muted-foreground underline"
                      onClick={() => setPlate({ text: current.suggested_plate ?? "", unreadable: false })}
                    >
                      Use the device's read: {current.suggested_plate}
                    </button>
                  )}
                  {current.suggested_plate && !current.plate_text && plate.text === current.suggested_plate && (
                    <p className="text-xs text-muted-foreground">
                      Prefilled from the device's read. Check it against the picture: the letters are often wrong.
                    </p>
                  )}
                </div>
                <label className="flex items-start gap-2 text-sm">
                  <input
                    type="checkbox"
                    className="mt-0.5 size-4"
                    checked={plate.unreadable}
                    onChange={(e) => setPlate({ text: plate.text, unreadable: e.target.checked })}
                  />
                  <span>
                    <span className="font-medium">Cannot be read</span>
                    <span className="block text-muted-foreground">Too blurred, dirty or hidden to read.</span>
                  </span>
                </label>
                {rearOnly && (
                  <p className="text-xs text-muted-foreground">
                    Only a rear or side is marked, so there is no plate to type. It is saved as a vehicle to ignore.
                  </p>
                )}
                {!rearOnly && !plateDecided && (
                  <p className="text-xs text-amber-800">
                    Type the plate number, or tick "Cannot be read", before accepting.
                  </p>
                )}
              </CardContent>
            </Card>
          )}

          {current && (
            <Card className="order-2">
              <CardHeader>
                <CardTitle className="text-base">Boxes</CardTitle>
                <CardDescription>
                  Dashed boxes are the AI's. Drag on the photo to draw, drag a box to move it, drag a
                  corner of the selected box to resize. Boxes you touch count as yours.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-4">
                <fieldset>
                  <legend className="mb-2 text-sm font-medium">
                    New box class <span className="hidden text-muted-foreground lg:inline">(keys 1–{HUB_CLASSES.length})</span>
                  </legend>
                  <div className="flex gap-2">
                    {HUB_CLASSES.map((name, id) => (
                      <Button
                        key={name}
                        type="button"
                        size="sm"
                        variant={drawClass === id ? "default" : "outline"}
                        aria-pressed={drawClass === id}
                        onClick={() => setDrawClass(id)}
                      >
                        <span style={{ color: colorOf(id) }}>■</span> {name}
                      </Button>
                    ))}
                  </div>
                </fieldset>
                {selected !== null && boxes[selected] && (
                  <div className="flex items-center gap-2 rounded-md border bg-muted/40 p-2 text-sm">
                    <span className="shrink-0">Selected box</span>
                    <select
                      aria-label="Class of the selected box"
                      className="h-9 min-w-0 flex-1 rounded-md border border-input bg-background px-2 text-sm"
                      value={boxes[selected].classId}
                      onChange={(e) =>
                        setBoxes(
                          boxes.map((box, i) =>
                            i === selected ? { ...box, classId: Number(e.target.value), origin: "human" } : box,
                          ),
                        )
                      }
                    >
                      {HUB_CLASSES.map((name, id) => (
                        <option key={name} value={id}>
                          {name}
                        </option>
                      ))}
                    </select>
                    <Button type="button" size="icon" variant="outline" onClick={removeSelected} aria-label="Delete box">
                      <Trash2 />
                    </Button>
                  </div>
                )}
                {frontMissing && (
                  <div role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
                    <p className="font-medium">No vehicle front on this image.</p>
                    <p>
                      {queue === "unusable"
                        ? "It was rejected for that reason. Draw the truck_front box to restore it, or leave it rejected."
                        : "Draw the truck_front box if you can see the front, otherwise press Reject. Images without a vehicle front are not used."}
                    </p>
                  </div>
                )}
                {tooManyFronts && (
                  <div role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
                    <p className="font-medium">{fronts} vehicle fronts are marked.</p>
                    <p>
                      Keep only the vehicle nearest the camera (the biggest one). Delete the others: select a box
                      and press Delete.
                    </p>
                  </div>
                )}
                {doubtful > 0 && (
                  <div className="rounded-md border border-red-200 bg-red-50 p-3 text-sm">
                    <p className="mb-2 text-red-900">
                      {doubtful} red {doubtful === 1 ? "box looks" : "boxes look"} wrong (low confidence, a
                      vehicle far in the background, or a plate that is not on the truck).
                    </p>
                    <Button type="button" size="sm" variant="outline" onClick={removeDoubtful}>
                      Remove {doubtful} doubtful {doubtful === 1 ? "box" : "boxes"}
                    </Button>
                  </div>
                )}
                {current.status !== "proposed" && current.status !== "new" && (
                  <Button type="button" variant="outline" className="w-full" disabled={busy} onClick={() => void sendBack()}>
                    <Undo2 />
                    Send back to review
                  </Button>
                )}
                {current.status === "reviewed" && (
                  <Button type="button" variant="outline" className="w-full" onClick={() => void toggleGolden()}>
                    <Star />
                    {current.golden ? "Remove from golden set" : "Add to golden set"}
                  </Button>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      {current && (
        <div className="fixed inset-x-0 bottom-0 z-20 border-t bg-background/95 p-3 shadow-[0_-4px_12px_rgba(0,0,0,0.06)] backdrop-blur lg:static lg:z-auto lg:border-0 lg:bg-transparent lg:p-0 lg:shadow-none lg:backdrop-blur-none">
          <div className="mx-auto flex max-w-screen-2xl gap-2">
            <Button type="button" size="lg" className="h-12 flex-1 text-base lg:h-10 lg:flex-none lg:px-8" disabled={busy || !canAccept(boxes, plate)} onClick={() => void finish(false)}>
              <Check /> {queue === "unusable" ? "Restore" : "Accept"} <span className="hidden lg:inline">↵</span>
            </Button>
            {history.length > 0 && (
              <Button type="button" size="lg" variant="outline" className="h-12 flex-none px-4 text-base lg:h-10" disabled={busy} onClick={goBack}>
                <Undo /> Back <span className="hidden lg:inline">(b)</span>
              </Button>
            )}
            <Button type="button" size="lg" variant="outline" className="h-12 flex-1 text-base lg:h-10 lg:flex-none" onClick={skip}>
              <SkipForward /> Skip <span className="hidden lg:inline">(s)</span>
            </Button>
            <Button type="button" size="lg" variant="outline" className="h-12 flex-1 text-base lg:h-10 lg:flex-none" disabled={busy} onClick={() => void finish(true)}>
              <Ban /> Reject <span className="hidden lg:inline">(u)</span>
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
