import { useEffect, useRef, useState } from "react";
import { HUB_CLASSES } from "../api/classes.gen";
import type { EventDetail, NotFrontKind, PlateProposal } from "../api/types.gen";
import { useApi } from "../ApiContext";
import type { EditableBox } from "../lib/editableBox";
import { BoxEditor, colorOf } from "./BoxEditor";
import { PlateZoom } from "./PlateZoom";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { BACKEND_QUESTION, boxesFromDetections, checklist, PROBLEM_TEXT, problemWith, startingPlate, toCaptureBody } from "../lib/captureReview";
import { isValidPlate, plateToShow, tidyPlate, type PlateEntry } from "../lib/review";
import { percent } from "../lib/captures";
import { GOLDEN_WARNING, KEY_LEGEND_GATE } from "../lib/captureReview";

const PLATE = HUB_CLASSES.indexOf("plate");
const FRONT = HUB_CLASSES.indexOf("truck_front");
const isTyping = (target: EventTarget | null) =>
  !!target && ["INPUT", "SELECT", "TEXTAREA"].includes((target as HTMLElement).tagName);

/** The picture's own size, which the enlarged plate needs and the event does not carry. */
function usePictureSize(url: string): { width: number; height: number } | null {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null);
  useEffect(() => {
    setSize(null);
    const image = new Image();
    image.onload = () => setSize({ width: image.naturalWidth, height: image.naturalHeight });
    image.src = url;
  }, [url]);
  return size;
}

interface Props {
  event: EventDetail & { image_url: string };
  /** Called after a decision is saved or taken back, with the updated capture. */
  onDone: (saved: boolean) => void;
  /** Audit: the device read, the backend answer and the Gemini suggestion stay hidden. */
  blind?: boolean;
}

export function CaptureCheck({ event, onDone, blind = false }: Props) {
  const api = useApi();
  // Neither question is pre-answered: a rear that is passed as a front would train the wrong thing.
  const [front, setFront] = useState<boolean | null>(event.review ? event.review.outcome !== "not_front" : null);
  const [near, setNear] = useState<boolean | null>(event.review?.near_enough ?? null);
  const [kind, setKind] = useState<NotFrontKind | null>(event.review?.not_front_kind ?? null);
  const [boxes, setBoxes] = useState<EditableBox[]>(() => boxesFromDetections(event.detections));
  const [selected, setSelected] = useState<number | null>(null);
  const [drawClass, setDrawClass] = useState(PLATE);
  const [plate, setPlate] = useState<PlateEntry>(() => (blind ? { text: "", unreadable: false } : startingPlate(event)));
  const [golden, setGolden] = useState(event.golden);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [proposal, setProposal] = useState<PlateProposal | null>(blind ? null : event.proposal);
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const size = usePictureSize(event.image_url);

  const plateField = useRef<HTMLInputElement>(null);
  const hasPlateBox = boxes.some((b) => b.classId === PLATE);
  const ask = async () => {
    setAsking(true);
    setAskError(null);
    try {
      setProposal((await api.proposePlate(event.id)).proposal);
    } catch (e) {
      setAskError(e instanceof Error ? e.message : "could not ask");
    } finally {
      setAsking(false);
    }
  };
  // A capture nobody has checked yet gets a suggestion as it opens.
  useEffect(() => {
    if (!blind && !proposal && !event.review && event.image_uploaded && hasPlateBox) void ask();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [event.id]);

  // Once both questions are answered and there is nothing typed yet (always so when blind), the
  // typist can go straight on to the plate: Y, C, the digits, Enter.
  useEffect(() => {
    if (front === true && near !== null && plate.text === "" && !plate.unreadable) plateField.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [front, near]);

  const problem = problemWith(front, near, kind, boxes, plate);
  const rows = checklist(front, near, kind, boxes, plate, event.verification).filter((row) => !(blind && row.question === BACKEND_QUESTION));
  const shown = plateToShow(boxes, selected);

  const exam = event.exam;
  const save = async () => {
    if (problem || saving || exam) return;
    if (golden && !window.confirm(GOLDEN_WARNING)) return;
    setSaving(true);
    setError(null);
    try {
      await api.reviewCapture(event.id, toCaptureBody(front === true, near, kind, boxes, plate));
      onDone(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "could not save");
      setSaving(false);
    }
  };

  const toggleGolden = async () => {
    if (event.image_id === null) return;
    setError(null);
    try {
      setGolden((await api.setGolden(event.image_id, !golden)).golden);
    } catch (e) {
      setError(e instanceof Error ? e.message : "could not change the golden set");
    }
  };

  const undo = async () => {
    if (golden && !window.confirm(GOLDEN_WARNING)) return;
    setSaving(true);
    setError(null);
    try {
      await api.undoCaptureReview(event.id);
      onDone(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "could not take it back");
      setSaving(false);
    }
  };

  const removeSelected = () => {
    if (selected === null) return;
    setBoxes(boxes.filter((_, i) => i !== selected));
    setSelected(null);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (isTyping(e.target) || exam) return;
      if (e.key === "Enter") void save();
      // The answer can move focus to the plate field; without this the key would be typed there.
      if ("ynYNcCfFrRsSvV".includes(e.key) && e.key.length === 1) e.preventDefault();
      if (e.key === "y" || e.key === "Y") setFront(true);
      else if (e.key === "n" || e.key === "N") setFront(false);
      else if (e.key === "c" || e.key === "C") setNear(true);
      else if (e.key === "f" || e.key === "F") setNear(false);
      else if (front === false && (e.key === "r" || e.key === "R")) setKind("rear");
      else if (front === false && (e.key === "s" || e.key === "S")) setKind("side");
      else if (front === false && (e.key === "v" || e.key === "V")) setKind("no_vehicle");
      else if (front === true && e.key === "1") setDrawClass(PLATE);
      else if (front === true && e.key === "2") setDrawClass(FRONT);
      else if (e.key === "Delete" || e.key === "Backspace") removeSelected();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [front, near, kind, boxes, plate, selected, saving, exam]);

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <div className="space-y-2">
        <BoxEditor
          imageUrl={event.image_url}
          boxes={front === false ? [] : boxes}
          selected={selected}
          drawClass={drawClass}
          onChange={(next) => front !== false && !exam && setBoxes(next)}
          onSelect={setSelected}
        />
        {front === true && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">Draw a</span>
            {[PLATE, FRONT].map((classId) => (
              <Button key={classId} type="button" size="sm" variant={drawClass === classId ? "default" : "outline"} onClick={() => setDrawClass(classId)}>
                <span className="mr-1 inline-block size-2 rounded-full" style={{ background: colorOf(classId) }} />
                {HUB_CLASSES[classId]}
              </Button>
            ))}
            <Button type="button" size="sm" variant="outline" disabled={selected === null} onClick={removeSelected}>
              Delete selected box
            </Button>
          </div>
        )}
      </div>

      <div className="space-y-4">
        {exam && (
          <Alert>
            <AlertDescription>Exam image: shown only. Its labels are fixed while it is in the exam.</AlertDescription>
          </Alert>
        )}
        <fieldset className="space-y-2" disabled={exam}>
          <legend className="text-sm font-medium">Is this the front of the vehicle nearest the camera?</legend>
          <div className="flex gap-2">
            <Button type="button" variant={front === true ? "default" : "outline"} aria-pressed={front === true} onClick={() => setFront(true)}>
              Yes (Y)
            </Button>
            <Button type="button" variant={front === false ? "default" : "outline"} aria-pressed={front === false} onClick={() => setFront(false)}>
              No, a rear or a side (N)
            </Button>
          </div>
        </fieldset>

        {front === false && (
          <fieldset className="space-y-2" disabled={exam}>
            <legend className="text-sm font-medium">What is it?</legend>
            <div className="flex flex-wrap gap-2">
              {(["rear", "side", "no_vehicle"] as const).map((value, i) => (
                <Button key={value} type="button" variant={kind === value ? "default" : "outline"} aria-pressed={kind === value} onClick={() => setKind(value)}>
                  {["Rear of the vehicle (R)", "Side of the vehicle (S)", "No vehicle (V)"][i]}
                </Button>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">It is kept as an example of what to ignore. The plate is never read from it.</p>
          </fieldset>
        )}

        {front === true && (
          <fieldset className="space-y-2" disabled={exam}>
            <legend className="text-sm font-medium">Is it close enough to the gate to read the plate?</legend>
            <div className="flex gap-2">
              <Button type="button" variant={near === true ? "default" : "outline"} aria-pressed={near === true} onClick={() => setNear(true)}>
                Yes, close (C)
              </Button>
              <Button type="button" variant={near === false ? "default" : "outline"} aria-pressed={near === false} onClick={() => setNear(false)}>
                No, too far (F)
              </Button>
            </div>
          </fieldset>
        )}

        <table className="w-full text-sm" data-testid="checklist">
          <tbody>
            {rows.map((row) => (
              <tr key={row.question} className="border-b last:border-0">
                <th scope="row" className="py-1 pr-2 text-left font-normal text-muted-foreground">
                  {row.question}
                </th>
                <td className={row.tone === "yes" ? "py-1 text-emerald-700" : row.tone === "no" ? "py-1 text-red-700" : "py-1 text-muted-foreground"}>{row.answer}</td>
              </tr>
            ))}
          </tbody>
        </table>

        {front === true && (
          <div className="space-y-3">
            {shown && size ? (
              <PlateZoom imageUrl={event.image_url} imageWidth={size.width} imageHeight={size.height} rect={shown.rect} />
            ) : (
              <p className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">No plate box. Draw one to see it enlarged.</p>
            )}
            <div className="space-y-2">
              <Label htmlFor="check-plate">What does the plate say?</Label>
              <Input
                id="check-plate"
                ref={plateField}
                value={plate.unreadable ? "" : plate.text}
                disabled={plate.unreadable || exam}
                onChange={(e) => setPlate({ text: e.target.value.toUpperCase(), unreadable: false })}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void save();
                }}
                placeholder="for example 1871 or 283KH"
                autoCapitalize="characters"
                autoComplete="off"
                spellCheck={false}
                className="h-12 font-mono text-xl tracking-widest"
                aria-invalid={!plate.unreadable && plate.text !== "" && !isValidPlate(plate.text)}
              />
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={plate.unreadable}
                  disabled={exam}
                  onChange={(e) => setPlate({ text: plate.text, unreadable: e.target.checked })}
                />
                Can't read it
              </label>
              {!blind && (
              <div className="text-sm" data-testid="proposal">
                {proposal?.readable && proposal.digits ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <span>
                      Gemini reads <span className="font-mono font-semibold">{`${proposal.digits}${proposal.letters ?? ""}`}</span> ({percent(proposal.confidence)} sure)
                    </span>
                    {plate.text !== `${proposal.digits}${proposal.letters ?? ""}` && (
                      <Button type="button" size="sm" variant="outline" onClick={() => setPlate({ text: `${proposal.digits}${proposal.letters ?? ""}`, unreadable: false })}>
                        Use this
                      </Button>
                    )}
                  </div>
                ) : proposal ? (
                  <span className="text-muted-foreground">Gemini cannot read this plate.</span>
                ) : asking ? (
                  <span className="text-muted-foreground">Asking Gemini...</span>
                ) : (
                  hasPlateBox && (
                    <Button type="button" size="sm" variant="outline" onClick={() => void ask()}>
                      Ask Gemini to read it
                    </Button>
                  )
                )}
                {askError && <p className="text-xs text-amber-700">{askError}</p>}
              </div>
              )}
              {!plate.unreadable && plate.text !== "" && tidyPlate(plate.text) !== plate.text && (
                <p className="text-xs text-muted-foreground">Saved as {tidyPlate(plate.text)}</p>
              )}
            </div>
          </div>
        )}

        {problem && <p className="text-sm text-amber-700">{PROBLEM_TEXT[problem]}</p>}
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        <p className="hidden text-xs text-muted-foreground lg:block">{KEY_LEGEND_GATE}</p>
        {!exam && (
        <div className="flex flex-wrap gap-2">
          <Button type="button" disabled={problem !== null || saving} onClick={() => void save()}>
            Save and next (Enter)
          </Button>
          {event.review && (
            <Button type="button" variant="outline" disabled={saving} onClick={() => void undo()}>
              Undo this check
            </Button>
          )}
          {event.review && !exam && event.image_id !== null && event.review.outcome !== "not_front" && (
            <Button type="button" variant="outline" disabled={saving} onClick={() => void toggleGolden()}>
              {golden ? "Remove from golden set" : "Add to golden set"}
            </Button>
          )}
        </div>
        )}
      </div>
    </div>
  );
}
