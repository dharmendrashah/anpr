import { useCallback, useEffect, useRef, useState } from "react";
import { HUB_CLASSES } from "../api/classes.gen";
import {
  canAccept,
  defaultPlate,
  deviceRead,
  hidesPlate,
  isDoubtful,
  isRearOnly,
  plateIsDecided,
  plateOnlyFits,
  boxesEdited,
  preAnswer,
  UNANSWERED,
  type Answers,
  boxName,
  plateToShow,
  REAR_ON_FRONT_MESSAGE,
  REAR_SIDE,
  rearOnFront,
  startingBoxes,
  toReviewBody,
  truckFrontCount,
  type PlateEntry,
} from "../lib/review";
import { PlateZoom } from "./PlateZoom";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { EventView, ImageView, NotFrontKind } from "../api/types.gen";
import { CheckQuestions } from "./CheckQuestions";
import { GateSaid } from "./GateSaid";
import { GOLDEN_WARNING, KEY_LEGEND_PICTURES, PROBLEM_TEXT, problemWith, toImageBody } from "../lib/captureReview";
import { ApiError } from "../api/client";
import { useApi } from "../ApiContext";
import type { EditableBox } from "../lib/editableBox";
import { BoxEditor, colorOf } from "./BoxEditor";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Ban, Check, SkipForward, Star, Trash2, Undo2, Undo } from "lucide-react";
import { reviewTimer } from "../lib/reviewTimer";
import { ARMED_NOTE, pressRear } from "../lib/rear";

/** What a person has changed on one image and not saved yet. The page keeps one per image id. */
export interface ReviewDraft {
  boxes: EditableBox[];
  selected: number | null;
  drawClass: number;
  plate: PlateEntry | null; // null: nothing typed yet, show what is saved
  answers: Answers; // only used when the picture has a capture
}


/** A change to the draft, applied to the newest copy, so two changes in one event both stay. */
export type DraftChange = (current: ReviewDraft | undefined) => ReviewDraft;

interface Props {
  image: ImageView;
  queue: string;
  /** The gate capture this picture came from, when it has one. The questions are asked only then. */
  capture?: EventView | null;
  draft: ReviewDraft | undefined;
  onDraftChange: (change: DraftChange) => void;
  canGoBack: boolean;
  onSaved: (saved: ImageView) => void;
  onSkip: () => void;
  onBack: () => void;
  /** Left arrow: the picture before this one in the list. */
  onPrevious?: () => void;
  onSentBack: (saved: ImageView) => void;
  onGoldenChanged: (saved: ImageView) => void;
  onPace: () => void; // the stopwatch lives outside React; the page redraws its numbers
  onPictureError?: () => void;
  /** Fetch the image again and drop the unsaved edit. */
  onReload: () => Promise<void>;
  /** True while a save or a send back is running, so the popup does not move away from it. */
  onBusy: (busy: boolean) => void;
  /** The popup asks this when Esc is pressed: true means the editor used the key to cancel something. */
  escape?: { current: (() => boolean) | null };
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

/** One image with its boxes, its plate field and the buttons that decide it. */
export function ReviewEditor({
  image,
  queue,
  capture = null,
  draft,
  onDraftChange,
  canGoBack,
  onSaved,
  onSkip,
  onBack,
  onPrevious,
  onSentBack,
  onGoldenChanged,
  onPace,
  onPictureError,
  onReload,
  onBusy,
  escape,
}: Props) {
  const api = useApi();
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    onBusy(busy);
    return () => onBusy(false);
  }, [busy, onBusy]);
  const [error, setError] = useState<string | null>(null);
  const [changed, setChanged] = useState(false); // the hub says someone else saved this image

  const blind = hidesPlate(image, queue);
  const asked = capture !== null && !image.exam; // the questions are asked, and Reject is not offered
  const start: ReviewDraft = {
    boxes: startingBoxes(image),
    selected: null,
    drawClass: 0,
    plate: null,
    answers: asked ? preAnswer(image, blind) : UNANSWERED,
  };
  const state = draft ?? start;
  const { boxes, selected, drawClass, answers } = state;
  const setAnswers = (next: Answers) => update({ answers: next });
  const answerFront = (front: boolean) => setAnswers({ front, near: front ? answers.near : null, kind: front ? null : answers.kind });
  const update = (change: Partial<ReviewDraft>) => onDraftChange((now) => ({ ...(now ?? start), ...change }));
  const [pending, setPending] = useState(false); // `r` asked for a second press
  const [armed, setArmed] = useState(false); // the next drag draws a rear or side
  const [hint, setHint] = useState<string | null>(null);
  // Any edit ends the "just changed by r" state, so it is cleared here and nowhere else.
  const commitBoxes = (next: EditableBox[], extra: Partial<ReviewDraft> = {}) => {
    if (armed && next.length > boxes.length) setArmed(false);
    setPending(false);
    setHint(null);
    update({ boxes: next.map((box) => (box.converted ? { ...box, converted: false } : box)), ...extra });
  };
  const setBoxes = (next: EditableBox[]) => commitBoxes(next);
  const setSelected = (index: number | null) => {
    setPending(false);
    setHint(null);
    update({ selected: index });
  };
  const setDrawClass = (id: number) => {
    setArmed(false);
    update({ drawClass: id });
  };

  const plate: PlateEntry = state.plate ?? defaultPlate(image, queue);
  const setPlate = (entry: PlateEntry) => update({ plate: entry });
  const plateDecided = plateIsDecided(plate);
  const shownPlate = plateToShow(boxes, selected);
  const exam = image.exam;
  const read = deviceRead(image, queue);
  const chipShows = read !== null && !plate.unreadable && plate.text !== read;
  // Chosen once when the image opens, so drawing a box never swaps the layout under the pointer.
  const [fullEditor, setFullEditor] = useState(() => !plateOnlyFits(queue, image, boxes) || (asked && answers.front === null));
  const plateOnly = !fullEditor;
  const plateField = useRef<HTMLInputElement>(null);

  const layoutTop = useRef<HTMLDivElement>(null);
  const openFullEditor = () => {
    reviewTimer.setLayout(image.id, "full editor");
    setFullEditor(true);
    // the plate layout may be scrolled down; the picture of the full layout is at the top
    // optional call: jsdom has no scrollIntoView
    requestAnimationFrame(() => layoutTop.current?.scrollIntoView?.({ block: "start" }));
  };
  const fillFromDeviceRead = () => {
    if (read === null) return;
    setPlate({ text: read, unreadable: false });
    // on a phone the cursor would open the keyboard
    if (window.matchMedia("(pointer: fine)").matches) plateField.current?.focus();
  };

  // A screen with a pointer starts on the plate field; a phone does not, or its keyboard would open.
  // With a question still open the focus stays on the page, so Y, N, C and F reach it.
  useEffect(() => {
    if (!exam && !(asked && answers.front === null) && window.matchMedia("(pointer: fine)").matches) plateField.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [exam]);
  // Once both questions are answered and no plate is typed yet, the typist goes straight on to it.
  useEffect(() => {
    if (asked && answers.front === true && answers.near !== null && plate.text === "" && !plate.unreadable && window.matchMedia("(pointer: fine)").matches)
      plateField.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [answers.front, answers.near]);

  const problem = asked ? problemWith(answers.front, answers.near, answers.kind, boxes, plate) : null;
  const acceptable = asked ? problem === null : canAccept(boxes, plate);
  const changesGolden = image.golden && (boxesEdited(image, boxes) || plate.text !== defaultPlate(image, queue).text || plate.unreadable !== defaultPlate(image, queue).unreadable || (asked && answers.front === false));

  const finish = useCallback(
    async (unusable: boolean) => {
      if (busy) return;
      if (!unusable && !acceptable) return; // the screen says why
      if (image.golden && (unusable || changesGolden) && !window.confirm(GOLDEN_WARNING)) return;
      // Exam and audit images, and rejects, are not typing samples.
      const timed = !unusable && !image.exam && !image.audit_pending && queue !== "audit";
      const ticket = timed ? reviewTimer.stop(image.id) : null;
      if (!timed) reviewTimer.abandon();
      setBusy(true);
      setError(null);
      try {
        const body = asked && !unusable ? toImageBody(answers, boxes, plate, image.reviewed_at) : toReviewBody(boxes, unusable, plate, image.reviewed_at);
        const saved = await api.review(image.id, body);
        reviewTimer.commit(queue, ticket, window.innerWidth);
        onSaved(saved);
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) setChanged(true);
        else setError(message(e));
      } finally {
        setBusy(false);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [api, boxes, busy, image, onSaved, plate, queue, acceptable, asked, answers, changesGolden],
  );

  const goBack = useCallback(() => {
    if (busy) return;
    onBack();
  }, [busy, onBack]);

  const sendBack = async () => {
    if (busy) return;
    if (image.golden && !window.confirm(GOLDEN_WARNING)) return;
    setBusy(true);
    setError(null);
    try {
      const saved = await api.reopen(image.id);
      reviewTimer.abandon();
      onSentBack(saved);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const toggleGolden = async () => {
    try {
      onGoldenChanged(await api.setGolden(image.id, !image.golden));
    } catch (e) {
      setError(message(e));
    }
  };

  const removeSelected = () => {
    if (selected !== null)
      commitBoxes(
        boxes.filter((_, i) => i !== selected),
        { selected: null },
      );
  };

  const rear = () => {
    const press = pressRear(boxes, selected, pending);
    if (press.kind === "none") return;
    setPending(press.kind === "pending");
    setArmed(press.kind === "armed");
    setHint(press.kind === "armed" ? null : press.note); // the armed note is shown while armed
    if (press.kind === "changed") update({ boxes: press.boxes });
  };

  useEffect(() => {
    if (!escape) return;
    escape.current = () => {
      if (!pending && !armed) return false;
      setPending(false);
      setArmed(false);
      setHint(null);
      return true;
    };
    return () => {
      escape.current = null;
    };
  });

  const fronts = truckFrontCount(boxes);
  const rearOnly = isRearOnly(boxes);
  const frontMissing = fronts === 0 && !rearOnly;
  // A rear-only save keeps no plate, no golden flag and no unreadable tick (the hub clears them).
  const losses = [
    image.plate_text ? "the typed plate" : null,
    image.golden ? "the golden flag" : null,
    image.plate_unreadable ? "the Cannot be read tick" : null,
  ].filter((one): one is string => one !== null);
  const tooManyFronts = fronts > 1;
  const doubtful = boxes.filter((box) => isDoubtful(box, boxes)).length;
  const removeDoubtful = () => {
    commitBoxes(
      boxes.filter((box) => !isDoubtful(box, boxes)),
      { selected: null },
    );
  };

  /** The keys of a check. True when the key was one of them, so nothing else acts on it. */
  const answerKey = (event: KeyboardEvent): boolean => {
    const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
    const kinds: Record<string, NotFrontKind> = { r: "rear", s: "side", v: "no_vehicle" };
    if (!["y", "n", "c", "f", "k", "r", "s", "v", "ArrowLeft", "ArrowRight"].includes(key)) return false;
    event.preventDefault(); // the answer can move the focus to the plate field; the key must not be typed there
    if (exam) return true;
    if (key === "y") answerFront(true);
    else if (key === "n") answerFront(false);
    else if ((key === "c" || key === "f") && answers.front === true) setAnswers({ ...answers, near: key === "c" });
    else if (key in kinds && answers.front === false) setAnswers({ ...answers, kind: kinds[key] ?? null });
    else if (key === "k" || key === "ArrowRight") onSkip();
    else if (key === "ArrowLeft") onPrevious?.();
    return true;
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return; // Cmd+U must not reject
      if (event.repeat) return; // a held key must not accept or reject a stream of images
      const target = event.target instanceof HTMLElement ? event.target : null;
      if (target && ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) return;
      if (event.key === "Enter" && target?.tagName === "BUTTON") return; // the button acts, not Accept
      if (pending && event.key !== "r" && !["Shift", "Control", "Alt", "Meta"].includes(event.key)) {
        setPending(false);
        setHint(null);
      }
      if (asked && answerKey(event)) return;
      if (event.key === "s") onSkip();
      else if (event.key === "b") goBack();
      else if (exam)
        return; // an exam image is only looked at
      else if (event.key === "Enter") void finish(false);
      else if (event.key === "u" && !asked) void finish(true);
      else if (event.key === "e" && plateOnly) openFullEditor();
      else if (plateOnly) return;
      else if (event.key === "r") rear();
      else if (event.key === "Delete" || event.key === "Backspace") removeSelected();
      else if (/^[1-9]$/.test(event.key) && Number(event.key) <= HUB_CLASSES.length) setDrawClass(Number(event.key) - 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  return (
    <div className="flex flex-col gap-4">
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {changed && (
        <Alert variant="destructive">
          <AlertDescription className="flex flex-wrap items-center gap-3">
            This image was changed by someone else. Reload shows their version and drops what you have not saved.
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() =>
                onReload().then(
                  () => setChanged(false),
                  (e: unknown) => setError(message(e)),
                )
              }
            >
              Reload
            </Button>
          </AlertDescription>
        </Alert>
      )}

      <div
        ref={layoutTop}
        className={plateOnly ? "mx-auto flex w-full max-w-2xl flex-col gap-4" : "grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]"}
      >
        {!plateOnly && (
          <Card className="overflow-hidden py-0 lg:sticky lg:top-0">
            <BoxEditor
              readOnly={exam}
              imageUrl={image.url}
              boxes={boxes}
              selected={selected}
              drawClass={armed ? REAR_SIDE : drawClass}
              onChange={setBoxes}
              onSelect={setSelected}
              onError={onPictureError}
              onLoad={() => {
                reviewTimer.imageLoaded(image.id, queue, "full editor");
                onPace();
              }}
            />
          </Card>
        )}

        <div className="flex flex-col gap-4">
          {exam && (
            <Card>
              <CardContent className="pt-6 text-sm text-muted-foreground">
                Exam image: typed on the exam screens. It is only shown here.
              </CardContent>
            </Card>
          )}
          {asked && (
            <Card>
              <CardContent className="space-y-4 pt-6">
                <CheckQuestions
                  answers={answers}
                  disabled={busy}
                  onFront={answerFront}
                  onNear={(near) => setAnswers({ ...answers, near })}
                  onKind={(kind) => setAnswers({ ...answers, kind })}
                />
                {problem && <p className="text-sm text-amber-700">{PROBLEM_TEXT[problem]}</p>}
                <p className="hidden text-xs text-muted-foreground lg:block">{KEY_LEGEND_PICTURES}</p>
              </CardContent>
            </Card>
          )}
          {!exam && (!asked || answers.front === true) && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Plate number</CardTitle>
                <CardDescription>Type what is written on the plate, digits then letters.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                {shownPlate ? (
                  <PlateZoom
                    imageUrl={image.url}
                    imageWidth={image.width}
                    imageHeight={image.height}
                    rect={shownPlate.rect}
                    {...(plateOnly
                      ? {
                          onLoad: () => {
                            reviewTimer.imageLoaded(image.id, queue, "plate-only");
                            onPace();
                          },
                          onError: onPictureError,
                        }
                      : {})}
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
                    ref={plateField}
                    data-leave-on-escape=""
                    onKeyDown={(e) => {
                      if (e.ctrlKey || e.metaKey || e.altKey) return;
                      if (e.key === "Enter") void finish(false);
                      else if (e.key === "Tab" && !e.shiftKey && plate.text === "" && chipShows) {
                        e.preventDefault(); // focus stays in the field
                        fillFromDeviceRead();
                      }
                    }}
                    placeholder="for example 1871 or 283KH"
                    inputMode="text"
                    autoCapitalize="characters"
                    autoComplete="off"
                    spellCheck={false}
                    className="h-12 font-mono text-xl tracking-widest"
                    aria-invalid={!plate.unreadable && plate.text !== "" && !plateDecided}
                  />
                  {chipShows && (
                    <div className="flex flex-wrap items-center gap-3">
                      <button
                        type="button"
                        className="rounded-md border border-dashed px-3 py-1.5 font-mono text-xl tracking-widest hover:bg-muted"
                        aria-label={`Use the device's read ${read}`}
                        onClick={fillFromDeviceRead}
                      >
                        {read}
                      </button>
                      <span className="text-xs text-muted-foreground">
                        Device read: check the picture, the letters are often wrong.
                        {plate.text === "" && <span className="hidden lg:inline"> Tab fills it in.</span>}
                      </span>
                    </div>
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
                  <p className="text-xs text-amber-800">Type the plate number, or tick "Cannot be read", before accepting.</p>
                )}
              </CardContent>
            </Card>
          )}

          {asked && !blind && capture && <GateSaid event={capture} onUse={(text) => setPlate({ text, unreadable: false })} />}

          {plateOnly && (
            <Button type="button" variant="outline" onClick={openFullEditor}>
              Edit boxes <span className="hidden lg:inline">(e)</span>
            </Button>
          )}

          {!plateOnly && !exam && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Boxes</CardTitle>
                <CardDescription>
                  Dashed boxes are the AI's. Drag on the photo to draw, drag a box to move it, drag a corner of the selected box to resize.
                  Boxes you touch count as yours.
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
                        <span style={{ color: colorOf(id) }}>■</span> {boxName(id)}
                      </Button>
                    ))}
                  </div>
                </fieldset>
                {!asked && (
                <div className="space-y-1">
                  <Button type="button" size="sm" variant="outline" onClick={rear}>
                    Rear or side <span className="hidden lg:inline">(r)</span>
                  </Button>
                  <p role="status" className="min-h-5 text-sm text-muted-foreground">
                    {armed ? ARMED_NOTE : hint}
                  </p>
                </div>
                )}
                {selected !== null && boxes[selected] && (
                  <div className="flex items-center gap-2 rounded-md border bg-muted/40 p-2 text-sm">
                    <span className="shrink-0">Selected box</span>
                    <select
                      aria-label="Class of the selected box"
                      className="h-9 min-w-0 flex-1 rounded-md border border-input bg-background px-2 text-sm"
                      value={boxes[selected].classId}
                      onChange={(e) =>
                        setBoxes(
                          boxes.map((box, i) => (i === selected ? { ...box, classId: Number(e.target.value), origin: "human" } : box)),
                        )
                      }
                    >
                      {HUB_CLASSES.map((name, id) => (
                        <option key={name} value={id}>
                          {boxName(id)}
                        </option>
                      ))}
                    </select>
                    <Button type="button" size="icon" variant="outline" onClick={removeSelected} aria-label="Delete box">
                      <Trash2 />
                    </Button>
                  </div>
                )}
                {rearOnFront(boxes) && (
                  <div role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
                    {REAR_ON_FRONT_MESSAGE}
                  </div>
                )}
                {!asked && rearOnly && losses.length > 0 && (
                  <div role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
                    Saving this as a rear or side also removes {losses.join(", ")}.
                  </div>
                )}
                {!asked && frontMissing && (
                  <div role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
                    <p className="font-medium">No vehicle front on this image.</p>
                    <p>
                      {queue === "unusable"
                        ? "It was rejected for that reason. Draw the front box to restore it, or leave it rejected."
                        : "Draw the front box if you can see the front, otherwise press Reject. Images without a vehicle front are not used."}
                    </p>
                  </div>
                )}
                {tooManyFronts && (
                  <div role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
                    <p className="font-medium">{fronts} vehicle fronts are marked.</p>
                    <p>Keep only the vehicle nearest the camera (the biggest one). Delete the others: select a box and press Delete.</p>
                  </div>
                )}
                {doubtful > 0 && (
                  <div className="rounded-md border border-red-200 bg-red-50 p-3 text-sm">
                    <p className="mb-2 text-red-900">
                      {doubtful} red {doubtful === 1 ? "box looks" : "boxes look"} wrong (low confidence, a vehicle far in the background,
                      or a plate that is not on the truck).
                    </p>
                    <Button type="button" size="sm" variant="outline" onClick={removeDoubtful}>
                      Remove {doubtful} doubtful {doubtful === 1 ? "box" : "boxes"}
                    </Button>
                  </div>
                )}
                {image.status !== "proposed" && image.status !== "new" && (
                  <Button type="button" variant="outline" className="w-full" disabled={busy} onClick={() => void sendBack()}>
                    <Undo2 />
                    Send back to review
                  </Button>
                )}
                {image.status === "reviewed" && (
                  <Button type="button" variant="outline" className="w-full" onClick={() => void toggleGolden()}>
                    <Star />
                    {image.golden ? "Remove from golden set" : "Add to golden set"}
                  </Button>
                )}
              </CardContent>
            </Card>
          )}

          <Card>
            <CardContent className="space-y-3 pt-6 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="secondary">{image.device}</Badge>
                <Badge variant="outline">{image.status.replace("_", " ")}</Badge>
                {image.golden && <Badge>golden</Badge>}
              </div>
              <p className="break-all font-mono text-xs text-muted-foreground">{image.id}</p>
              {image.reviewed_at && (
                <p className="text-xs text-muted-foreground">Last decision {new Date(image.reviewed_at).toLocaleString()}</p>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      <div className="sticky bottom-0 z-20 -mx-1 border-t bg-background/95 p-3 backdrop-blur lg:static lg:z-auto lg:border-0 lg:bg-transparent lg:p-0 lg:backdrop-blur-none">
        <div className="mx-auto flex max-w-screen-2xl gap-2">
          {!exam && (
            <Button
              type="button"
              size="lg"
              className="h-12 flex-1 text-base lg:h-10 lg:flex-none lg:px-8"
              disabled={busy || !acceptable}
              onClick={() => void finish(false)}
            >
              <Check /> {queue === "unusable" ? "Restore" : "Accept"} <span className="hidden lg:inline">↵</span>
            </Button>
          )}
          {canGoBack && (
            <Button
              type="button"
              size="lg"
              variant="outline"
              className="h-12 flex-none px-4 text-base lg:h-10"
              disabled={busy}
              onClick={() => void goBack()}
            >
              <Undo /> Back <span className="hidden lg:inline">(b)</span>
            </Button>
          )}
          <Button type="button" size="lg" variant="outline" className="h-12 flex-1 text-base lg:h-10 lg:flex-none" onClick={onSkip}>
            <SkipForward /> {asked ? "Next" : "Skip"} <span className="hidden lg:inline">({asked ? "k" : "s"})</span>
          </Button>
          {!exam && !asked && (
            <Button
              type="button"
              size="lg"
              variant="outline"
              className="h-12 flex-1 text-base lg:h-10 lg:flex-none"
              disabled={busy}
              onClick={() => void finish(true)}
            >
              <Ban /> Reject <span className="hidden lg:inline">(u)</span>
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
