import { useCallback, useEffect, useState } from "react";
import { HUB_CLASSES } from "../api/classes.gen";
import type { ImageView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { BoxEditor, colorOf, type EditableBox } from "../components/BoxEditor";
import { startingBoxes, toReviewBody } from "../lib/review";

const QUEUES = [
  { value: "proposed", label: "To review (least sure first)" },
  { value: "audit", label: "AI audit" },
  { value: "new", label: "No proposals" },
  { value: "reviewed", label: "Reviewed" },
] as const;

const PAGE = 20;

function message(error: unknown): string {
  return error instanceof Error ? error.message : "something went wrong";
}

export function Review() {
  const api = useApi();
  const [queue, setQueue] = useState<string>("proposed");
  const [images, setImages] = useState<ImageView[]>([]);
  const [total, setTotal] = useState(0);
  // Edits belong to one image. Keying them by id means an image never shows another one's boxes,
  // not even for a single render (a key press in that moment would save the wrong labels).
  const [draft, setDraft] = useState<{ id: string; boxes: EditableBox[]; selected: number | null } | null>(null);
  const [drawClass, setDrawClass] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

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

  const finish = useCallback(
    async (unusable: boolean) => {
      if (!current || busy) return;
      setBusy(true);
      setError(null);
      try {
        const saved = await api.review(current.id, toReviewBody(boxes, unusable));
        const rest = images.slice(1);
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
    [api, boxes, busy, current, images, load, queue],
  );

  const skip = useCallback(() => setImages((list) => (list.length > 1 ? [...list.slice(1), ...list.slice(0, 1)] : list)), []);

  const removeSelected = useCallback(() => {
    if (selected === null) return;
    setDraft({ id: current?.id ?? "", boxes: boxes.filter((_, i) => i !== selected), selected: null });
  }, [boxes, current, selected]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && ["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) return;
      if (event.key === "Enter") void finish(false);
      else if (event.key === "Delete" || event.key === "Backspace") removeSelected();
      else if (event.key === "s") skip();
      else if (event.key === "u") void finish(true);
      else if (/^[1-9]$/.test(event.key) && Number(event.key) <= HUB_CLASSES.length) setDrawClass(Number(event.key) - 1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [finish, removeSelected, skip]);

  const toggleGolden = async () => {
    if (!current) return;
    try {
      const updated = await api.setGolden(current.id, !current.golden);
      setImages((list) => list.map((image, i) => (i === 0 ? updated : image)));
    } catch (e) {
      setError(message(e));
    }
  };

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
      <section>
        {current ? (
          <BoxEditor
            imageUrl={current.url}
            boxes={boxes}
            selected={selected}
            drawClass={drawClass}
            onChange={setBoxes}
            onSelect={setSelected}
          />
        ) : (
          <p className="rounded border border-dashed border-slate-600 p-10 text-center text-slate-400">
            {loading ? "Loading…" : "Nothing in this queue."}
          </p>
        )}
      </section>
      <aside className="space-y-4">
        <label className="block text-sm">
          <span className="mb-1 block text-slate-400">Queue</span>
          <select
            className="w-full rounded bg-slate-800 p-2"
            value={queue}
            onChange={(e) => setQueue(e.target.value)}
          >
            {QUEUES.map((q) => (
              <option key={q.value} value={q.value}>
                {q.label}
              </option>
            ))}
          </select>
        </label>
        <p className="text-sm text-slate-400">{total} images in this queue</p>
        {error && (
          <p role="alert" className="rounded bg-red-900/60 p-2 text-sm text-red-100">
            {error}
          </p>
        )}
        {current && (
          <>
            <p className="break-all text-xs text-slate-500">
              {current.device} · {current.id} · {current.status}
            </p>
            <fieldset>
              <legend className="mb-1 text-sm text-slate-400">New box class (keys 1–{HUB_CLASSES.length})</legend>
              <div className="flex gap-2">
                {HUB_CLASSES.map((name, id) => (
                  <button
                    key={name}
                    type="button"
                    aria-pressed={drawClass === id}
                    onClick={() => setDrawClass(id)}
                    className={`rounded px-3 py-1 text-sm ${drawClass === id ? "bg-slate-200 text-slate-900" : "bg-slate-800"}`}
                  >
                    <span style={{ color: colorOf(id) }}>■</span> {name}
                  </button>
                ))}
              </div>
            </fieldset>
            {selected !== null && boxes[selected] && (
              <div className="flex items-center gap-2 text-sm">
                <span>Selected box:</span>
                <select
                  aria-label="Class of the selected box"
                  className="rounded bg-slate-800 p-1"
                  value={boxes[selected].classId}
                  onChange={(e) =>
                    setBoxes(
                      boxes.map((box, i) => (i === selected ? { ...box, classId: Number(e.target.value), origin: "human" } : box)),
                    )
                  }
                >
                  {HUB_CLASSES.map((name, id) => (
                    <option key={name} value={id}>
                      {name}
                    </option>
                  ))}
                </select>
                <button type="button" onClick={removeSelected} className="rounded bg-slate-800 px-2 py-1">
                  Delete
                </button>
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => void finish(false)}
                className="rounded bg-emerald-600 px-4 py-2 font-medium disabled:opacity-50"
              >
                Accept ↵
              </button>
              <button type="button" onClick={skip} className="rounded bg-slate-800 px-3 py-2">
                Skip (s)
              </button>
              <button type="button" disabled={busy} onClick={() => void finish(true)} className="rounded bg-slate-800 px-3 py-2 disabled:opacity-50">
                Unusable (u)
              </button>
              {current.status === "reviewed" && (
                <button type="button" onClick={() => void toggleGolden()} className="rounded bg-amber-600 px-3 py-2">
                  {current.golden ? "Remove from golden set" : "Add to golden set"}
                </button>
              )}
            </div>
            <p className="text-xs text-slate-500">
              Dashed boxes are the AI's. Drag on empty space to draw, drag a box to move it, drag a corner of the
              selected box to resize. Boxes you touch count as yours.
            </p>
          </>
        )}
      </aside>
    </div>
  );
}
