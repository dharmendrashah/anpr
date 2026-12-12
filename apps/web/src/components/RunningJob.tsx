import type { JobRecord } from "../api/types.gen";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { estimate, formatDuration } from "../lib/eta";
import { kindName } from "../lib/trainingWords";

const clock = (date: Date): string => date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function RunningJob({ job, now }: { job: JobRecord; now: Date }) {
  const e = estimate(job, now);
  const title = `${kindName(job)} (${job.id})`;
  return (
    <Card className="border-primary/30">
      <CardHeader>
        <CardTitle className="text-base">{title}</CardTitle>
        <CardDescription>
          {job.status === "queued" && "Waiting for a worker machine to start."}
          {job.attempts > 1 && ` Attempt ${job.attempts} of 3: the earlier machine was reclaimed by Google (spot machines can be).`}
          {e?.stage === "preparing" &&
            `Preparing: starting the machine and the data. Running for ${formatDuration(e.elapsedSeconds)}; the first epoch usually starts after about 4 min.`}
          {e && e.stage !== "preparing" && `Epoch ${e.done} of ${e.total}, about ${formatDuration(e.secondsPerStep ?? 0)} per epoch.`}
        </CardDescription>
      </CardHeader>
      {e && e.stage !== "preparing" && e.remainingSeconds !== null && e.finishAt !== null && (
        <CardContent className="space-y-3">
          <Progress value={e.percent} aria-label="Training progress" />
          <div className="grid gap-2 text-sm sm:grid-cols-3">
            <p>
              <span className="text-muted-foreground">Done</span> {e.percent}%
            </p>
            <p>
              <span className="text-muted-foreground">Running for</span> {formatDuration(e.elapsedSeconds)}
            </p>
            <p>
              <span className="text-muted-foreground">About</span> {formatDuration(e.remainingSeconds)}{" "}
              <span className="text-muted-foreground">left, finishing around</span> {clock(e.finishAt)}
            </p>
          </div>
          <p className="text-xs text-muted-foreground">
            The last 2 minutes are spent measuring the new model on the golden set and saving it.
          </p>
        </CardContent>
      )}
    </Card>
  );
}
