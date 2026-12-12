import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { useApi } from "../ApiContext";
import { Button } from "@/components/ui/button";
import { CAPTURE_DEFAULTS, parseCaptureQuery, toEventQuery } from "../lib/captures";
import { SIDES, checkLink, parseSide, type Side } from "../lib/check";
import { CaptureList } from "./CaptureList";
import { CheckAll } from "./CheckAll";
import { CheckPassed } from "./CheckPassed";
import { Review } from "./Review";

const SIDE_LABEL: Record<Side, string> = { all: "All", gate: "From the gate", pictures: "Older pictures", passed: "Passed by backend" };
const REFRESH_MS = 30000;
const NO_DISTANCE_HOURS = 720;

interface Counts {
  needLook: number | null;
  needPlate: number | null;
  noDistance: number | null;
  corrected: number | null;
  checked: number | null;
}

/** One line of what is waiting, each count a link to the list behind it. A count that cannot be read is left out. */
function CountsLine() {
  const api = useApi();
  const [counts, setCounts] = useState<Counts>({ needLook: null, needPlate: null, noDistance: null, corrected: null, checked: null });

  // a slow scan on the hub, so it is read once, not every refresh
  useEffect(() => {
    let live = true;
    api.edgeEvents({ view: "all", near: "unanswered", hours: NO_DISTANCE_HOURS, limit: 1 }).then(
      (page) => live && setCounts((now) => ({ ...now, noDistance: page.total })),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api]);

  useEffect(() => {
    let live = true;
    const read = () => {
      api.edgeEvents({ ...toEventQuery(parseCaptureQuery(CAPTURE_DEFAULTS)), limit: 1 }).then(
        (page) => live && setCounts((now) => ({ ...now, needLook: page.counts.needs_look })),
        () => undefined,
      );
      api.imageCounts().then(
        (page) => live && setCounts((now) => ({ ...now, needPlate: page.queues.needs_plate ?? 0 })),
        () => undefined,
      );
      api.trainingTally().then(
        (tally) => live && setCounts((now) => ({ ...now, corrected: tally.corrected, checked: tally.checked_read })),
        () => undefined,
      );
    };
    read();
    const timer = setInterval(read, REFRESH_MS);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [api]);

  const parts: ReactNode[] = [];
  if (counts.needLook !== null)
    parts.push(
      <Link key="look" to={checkLink("gate", { view: "needs-look" })} className="underline underline-offset-2">
        {counts.needLook} gate captures need a look
      </Link>,
    );
  if (counts.noDistance)
    parts.push(
      <Link
        key="distance"
        to="/check/run"
        title="Checked fronts where nobody said whether the vehicle is close enough for its plate to be read. Opens one at a time. The count includes reference pictures, which cannot be changed."
        className="underline underline-offset-2"
      >
        Fronts with no close-or-far answer: {counts.noDistance}
      </Link>,
    );
  if (counts.needPlate !== null)
    parts.push(
      <Link key="plate" to={checkLink("pictures", { queue: "needs_plate" })} className="underline underline-offset-2">
        {counts.needPlate} pictures need a plate
      </Link>,
    );
  if (counts.checked)
    parts.push(
      <span key="wrong">
        {counts.corrected} of {counts.checked} gate checks since the last training run were corrected or not a front
      </span>,
    );
  if (parts.length === 0) return null;
  return (
    <p className="text-sm text-muted-foreground" data-testid="counts-line">
      {parts.flatMap((part, i) => (i === 0 ? [part] : [", ", part]))}
    </p>
  );
}

/** One place to check pictures. Each side keeps its own filters in the address; switching drops the other side's. */
export function Check() {
  const [params, setParams] = useSearchParams();
  const side = parseSide(params.get("side"));
  const pick = (next: Side) => {
    if (next !== side) setParams(next === "all" ? {} : { side: next });
  };
  return (
    <div className="space-y-4">
      <CountsLine />
      <div role="group" aria-label="Where the picture comes from" className="flex flex-wrap gap-2">
        {SIDES.map((one) => (
          <Button
            key={one}
            type="button"
            size="sm"
            variant={side === one ? "default" : "outline"}
            aria-pressed={side === one}
            onClick={() => pick(one)}
          >
            {SIDE_LABEL[one]}
          </Button>
        ))}
        <Button asChild size="sm" variant="outline" className="ml-auto">
          <Link to="/check/run?run=new">Check one by one</Link>
        </Button>
      </div>
      {side === "all" ? <CheckAll /> : side === "gate" ? <CaptureList /> : side === "passed" ? <CheckPassed /> : <Review />}
    </div>
  );
}
