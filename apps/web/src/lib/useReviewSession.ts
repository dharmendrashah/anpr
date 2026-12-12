import { useState } from "react";
import type { ImageView } from "../api/types.gen";
import type { ReviewSession } from "../components/ReviewDialog";
import type { ReviewDraft } from "../components/ReviewEditor";

const HISTORY = 30; // how many decisions of this session can be stepped back through

/** What a page keeps for the review popup, so it survives the popup closing. `onChanged` runs when a copy was saved. */
export function useReviewSession(onChanged: () => void): ReviewSession {
  const [saved, setSaved] = useState<Record<string, ImageView>>({});
  const [drafts, setDrafts] = useState<Record<string, ReviewDraft>>({});
  const [history, setHistory] = useState<string[]>([]);
  const [, setPaceTick] = useState(0); // the stopwatch lives outside React; this redraws its numbers
  return {
    saved,
    drafts,
    history,
    setDraft: (id, change) => setDrafts((all) => ({ ...all, [id]: change(all[id]) })),
    recordSaved: (image) => {
      setSaved((all) => ({ ...all, [image.id]: image }));
      setHistory((all) => [image.id, ...all.filter((id) => id !== image.id)].slice(0, HISTORY));
      setDrafts(({ [image.id]: _gone, ...rest }) => rest);
      onChanged();
    },
    update: (image) => {
      setSaved((all) => ({ ...all, [image.id]: image }));
      onChanged();
    },
    forget: (id) => {
      setHistory((all) => all.filter((other) => other !== id));
      setDrafts(({ [id]: _gone, ...rest }) => rest);
    },
    popHistory: () => {
      const [last, ...older] = history;
      setHistory(older);
      return last;
    },
    onPace: () => setPaceTick((n) => n + 1),
  };
}
