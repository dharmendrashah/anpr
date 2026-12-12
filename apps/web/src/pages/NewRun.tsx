import { useState } from "react";
import { PictureWithBoxes } from "../components/PictureWithBoxes";
import { NewPanel } from "../components/NewPanel";
import { Done, PictureFailed, PictureLoading, RunHeader, RunNotice } from "../components/RunParts";
import { checkLink } from "../lib/check";
import { boxesFromDetections } from "../lib/captureReview";
import { plateOf } from "../lib/captures";
import { missingFlow, newFlow, type NewPicture } from "../lib/checkFlows";
import { leftCount } from "../lib/checkQueue";
import type { NewAnswer } from "../lib/checkAnswer";
import type { CheckItem } from "../api/types.gen";
import { plateToShow } from "../lib/review";
import { useCheckSession } from "../lib/useCheckSession";
import { useOtherQueue } from "../lib/useOtherQueue";
import { usePictureSize } from "../lib/usePictureSize";

type Session = ReturnType<typeof useCheckSession<NewPicture, NewAnswer, unknown>>;

/** Gate captures nobody has checked: front or not, close or far, and the plate. */
export function NewRun() {
  const session = useCheckSession(newFlow);
  const otherWaiting = useOtherQueue(missingFlow.query);
  const { queue, picture } = session;
  const item = queue.current;
  const left = leftCount(queue);
  const counts = [left === null ? null : `about ${left} left`, `checked now: ${queue.answered}`, queue.skipped > 0 ? `skipped ${queue.skipped}` : null].filter((part): part is string => part !== null);

  return (
    <div className="space-y-4">
      <RunHeader title="New captures" counts={counts} switchTo={otherWaiting > 0 ? { label: "Fronts with no close-or-far answer", to: "/check/run" } : null} />
      <RunNotice notice={session.notice} canUndo={session.canUndo} onUndo={() => void session.undo()} />
      {item === null ? (
        <Done reading={session.reading} error={session.readError} onRetry={session.reload} />
      ) : picture.kind === "ready" ? (
        <NewCard key={item.id} item={item} picture={picture.picture} session={session} />
      ) : (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          {picture.kind === "failed" ? <PictureFailed message={picture.message} onRetry={session.reload} /> : <PictureLoading />}
        </div>
      )}
    </div>
  );
}

/** One capture. It is rebuilt for each one, so its boxes and typed plate start fresh. */
function NewCard({ item, picture, session }: { item: CheckItem; picture: NewPicture; session: Session }) {
  const [boxes, setBoxes] = useState(() => boxesFromDetections(picture.event.detections));
  const [selected, setSelected] = useState<number | null>(null);
  const size = usePictureSize(picture.url);
  const plateBox = plateToShow(boxes, null);

  const deleteBox = () => {
    if (selected === null) return;
    setBoxes(boxes.filter((_, i) => i !== selected));
    setSelected(null);
  };

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <PictureWithBoxes url={picture.url} boxes={boxes} selected={selected} onPick={(i) => setSelected(i === selected ? null : i)} />
      <NewPanel
        boxes={boxes}
        zoom={plateBox && size ? { url: picture.url, width: size.width, height: size.height, rect: plateBox.rect } : null}
        gateRead={plateOf(picture.event)}
        saving={session.busy}
        editorLink={checkLink("gate", { open: item.id })}
        selected={selected}
        onAnswer={(answer) => void session.answer(answer)}
        onDeleteBox={deleteBox}
        onSkip={session.skip}
        onUndo={() => void session.undo()}
      />
    </div>
  );
}
