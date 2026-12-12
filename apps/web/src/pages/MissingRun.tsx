import { CheckPanel, NOT_FRONT_BUTTONS } from "../components/CheckPanel";
import { PictureWithBoxes } from "../components/PictureWithBoxes";
import { Done, PictureFailed, PictureLoading, PlateLine, RunHeader } from "../components/RunParts";
import { checkLink } from "../lib/check";
import { missingFlow, newFlow } from "../lib/checkFlows";
import { leftCount } from "../lib/checkQueue";
import { startingBoxes } from "../lib/review";
import { useCheckKeys } from "../lib/useCheckKeys";
import { useCheckSession } from "../lib/useCheckSession";
import { useOtherQueue } from "../lib/useOtherQueue";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Fronts nobody said close or far about: one picture, one tap, saved. */
export function MissingRun() {
  const session = useCheckSession(missingFlow);
  const otherWaiting = useOtherQueue(newFlow.query);
  const { queue, picture } = session;
  const item = queue.current;
  const left = leftCount(queue);
  const editorLink = item ? checkLink("gate", { open: item.id }) : checkLink("gate", {});
  const ready = item !== null && picture.kind === "ready";

  useCheckKeys({
    "1": () => ready && void session.answer({ kind: "near", distance: "close" }),
    "2": () => ready && void session.answer({ kind: "near", distance: "far" }),
    ...Object.fromEntries(NOT_FRONT_BUTTONS.map((one) => [one.key, () => ready && void session.answer({ kind: "not_front", why: one.why })])),
    s: session.skip,
    z: () => void session.undo(),
  });

  const counts = [
    left === null ? null : `about ${left} left`,
    `answered now: ${queue.answered}`,
    queue.skipped > 0 ? `skipped ${queue.skipped}` : null,
    queue.frozen > 0 ? `${plural(queue.frozen, "reference picture", "reference pictures")} not shown` : null,
  ].filter((part): part is string => part !== null);

  return (
    <div className="space-y-4">
      <RunHeader title="Fronts with no close-or-far answer" counts={counts} switchTo={otherWaiting > 0 ? { label: "New captures", to: "/check/run?run=new" } : null} />
      {item === null ? (
        <Done reading={session.reading} error={session.readError} onRetry={session.reload} />
      ) : (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <div className="space-y-3">
            {picture.kind === "ready" ? (
              <>
                <PictureWithBoxes url={picture.picture.url} boxes={startingBoxes(picture.picture)} />
                <PlateLine image={picture.picture} />
              </>
            ) : picture.kind === "failed" ? (
              <PictureFailed message={picture.message} onRetry={session.reload} />
            ) : (
              <PictureLoading />
            )}
          </div>
          <CheckPanel
            saving={session.busy}
            waiting={!ready}
            editorLink={editorLink}
            notice={session.notice}
            canUndo={session.canUndo}
            onAnswer={(answer) => void session.answer(answer)}
            onSkip={session.skip}
            onUndo={() => void session.undo()}
          />
        </div>
      )}
    </div>
  );
}
