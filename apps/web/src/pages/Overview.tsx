import { useCallback, useEffect, useState } from "react";
import { ArrowRight, Ban, Type, CheckCircle2, CircleAlert, ClipboardList, Images, ShieldCheck, Sparkles } from "lucide-react";
import { Link } from "react-router";
import type { ModelTypeSummary, Stats } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { TRIAL_NOTE, isTrial } from "../lib/modelTypes";
import { modelScore } from "../lib/trainingWords";

const GOLDEN_TARGET = 200;

export function Overview({ onGoToReview }: { onGoToReview?: () => void }) {
  const api = useApi();
  const [stats, setStats] = useState<Stats | null>(null);
  const [types, setTypes] = useState<ModelTypeSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api.stats().then(setStats, (e: unknown) => setError(e instanceof Error ? e.message : "failed"));
    api.modelTypes().then((t) => setTypes(t.items), () => undefined);
  }, [api]);

  useEffect(load, [load]);

  const createGolden = async () => {
    setBusy(true);
    setNotice(null);
    try {
      const result = await api.createGoldenSet(GOLDEN_TARGET);
      setNotice(
        result.added === 0
          ? "Nothing to add: there are no more human-reviewed vehicles to choose from."
          : `Added ${result.added} images. The golden set now has ${result.golden_total}.`,
      );
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed");
    } finally {
      setBusy(false);
    }
  };

  if (error) {
    return (
      <Alert variant="destructive" role="alert">
        <AlertDescription>{error}</AlertDescription>
      </Alert>
    );
  }
  if (!stats) {
    return (
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((n) => (
          <Skeleton key={n} className="h-32" />
        ))}
      </div>
    );
  }

  const { images } = stats;
  const unreleased = types.filter((type) => type.chosen_not_released);
  const status = images.by_status;
  const waiting = status["proposed"] ?? 0;
  const trusted = (status["auto_accepted"] ?? 0) + (status["reviewed"] ?? 0);
  const reviewed = status["reviewed"] ?? 0;
  const rejected = status["unusable"] ?? 0;
  const goldenPercent = Math.min(100, Math.round((images.golden / GOLDEN_TARGET) * 100));

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">Overview</h2>
        <p className="text-sm text-muted-foreground">Where the data and the models stand right now.</p>
      </div>

      {images.golden === 0 ? (
        <Alert>
          <CircleAlert />
          <AlertTitle>No golden set yet</AlertTitle>
          <AlertDescription>
            Review images and add some to the golden set. No model can be chosen without it.
          </AlertDescription>
        </Alert>
      ) : null}

      {unreleased.length > 0 && (
        <Alert data-testid="not-released">
          <CircleAlert />
          <AlertTitle>Chosen but not released</AlertTitle>
          <AlertDescription>
            <span>
              {unreleased.map((type) => `${type.label} v${type.chosen?.version ?? "?"}`).join(", ")}: the gates do not run {unreleased.length === 1 ? "it" : "them"} yet.{" "}
              <Link to="/releases" className="underline underline-offset-4">Go to Releases</Link>
            </span>
          </AlertDescription>
        </Alert>
      )}

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
        <Stat icon={<Images className="size-4" />} label="Images" value={images.total} note="in the hub" />
        <Stat icon={<Sparkles className="size-4" />} label="Trusted for training" value={trusted} note="reviewed or auto-accepted" />
        <Stat icon={<ClipboardList className="size-4" />} label="Waiting for you" value={waiting} note="AI is not sure" highlight={waiting > 0} />
        <Stat icon={<ShieldCheck className="size-4" />} label="Golden set" value={images.golden} note={`target ${GOLDEN_TARGET}`} />
        <Stat icon={<Ban className="size-4" />} label="Rejected" value={rejected} note="no vehicle front found" />
        <Stat
          icon={<Type className="size-4" />}
          label="Plates typed"
          value={images.plates_typed}
          note={`${images.plates_unreadable} marked unreadable`}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">What to do next</CardTitle>
            <CardDescription>A person's review is what makes the models better.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div>
              <div className="mb-1 flex justify-between text-sm">
                <span>Golden set progress</span>
                <span className="text-muted-foreground">
                  {images.golden} / {GOLDEN_TARGET}
                </span>
              </div>
              <Progress value={goldenPercent} />
            </div>
            <ul className="space-y-2 text-sm">
              <Step done={waiting === 0} text={`Review the ${waiting} images the AI was unsure about`} />
              <Step done={images.audit_pending === 0} text={`Check ${images.audit_pending} auto-accepted images (AI audit)`} />
              <Step done={reviewed > 0 && images.plates_typed >= reviewed} text={`Type the plate number on every reviewed image (${images.plates_typed} of ${reviewed} done)`} />
              <Step done={images.golden >= GOLDEN_TARGET} text={`Add about ${GOLDEN_TARGET} reviewed images to the golden set (${reviewed} reviewed so far)`} />
              <Step done={false} text="Train again on the Models page. A model is chosen only when it beats the chosen one on the golden set" />
            </ul>
            <div className="flex flex-wrap gap-2">
              {onGoToReview && (
                <Button onClick={onGoToReview}>
                  Start reviewing <ArrowRight />
                </Button>
              )}
              {images.golden < GOLDEN_TARGET && reviewed > 0 && (
                <Button variant="outline" disabled={busy} onClick={() => void createGolden()}>
                  <ShieldCheck /> Create golden set
                </Button>
              )}
            </div>
            <p className="text-xs text-muted-foreground">
              The golden set is the exam the models are marked on. It takes about {GOLDEN_TARGET} of your reviewed
              images, one per vehicle and spread over the cameras. Those vehicles are never used for training.
            </p>
            {notice && (
              <p role="status" className="rounded-md border bg-muted/50 p-2 text-sm">
                {notice}
              </p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Models</CardTitle>
            <CardDescription>The four models, in the order a vehicle goes through them.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {types.map((type) => (
              <ModelTile key={type.task} type={type} />
            ))}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function Stat({
  icon,
  label,
  value,
  note,
  highlight = false,
}: {
  icon: React.ReactNode;
  label: string;
  value: number;
  note: string;
  highlight?: boolean;
}) {
  return (
    <Card className={highlight ? "border-primary/40" : undefined}>
      <CardHeader className="pb-2">
        <CardDescription className="flex items-center gap-2">
          {icon}
          {label}
        </CardDescription>
        <CardTitle className="text-3xl tabular-nums">{value.toLocaleString()}</CardTitle>
      </CardHeader>
      <CardContent className="text-xs text-muted-foreground">{note}</CardContent>
    </Card>
  );
}

function Step({ done, text }: { done: boolean; text: string }) {
  return (
    <li className="flex items-start gap-2">
      {done ? (
        <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-green-600" />
      ) : (
        <span className="mt-0.5 size-4 shrink-0 rounded-full border-2 border-muted-foreground/40" />
      )}
      <span className={done ? "text-muted-foreground line-through" : undefined}>{text}</span>
    </li>
  );
}

function ModelTile({ type }: { type: ModelTypeSummary }) {
  const steps = [
    { label: "Trained", done: type.chosen !== null || type.newest_candidate !== null },
    { label: "Chosen", done: type.chosen !== null },
    ...(type.in_bundle ? [{ label: "On the gates", done: type.chosen !== null && !type.chosen_not_released }] : []),
  ];
  return (
    <div className="space-y-1 rounded-md border p-3 text-sm">
      <div className="flex items-center justify-between gap-3">
        <Link to={`/training/${type.task}`} className="font-medium underline-offset-4 hover:underline">{type.label}</Link>
        <span className="text-muted-foreground">{type.chosen ? `v${type.chosen.version}` : "None chosen"}</span>
      </div>
      {isTrial(type.task) && <p className="text-xs text-muted-foreground">{TRIAL_NOTE}</p>}
      {type.chosen && <p className="text-xs text-muted-foreground">{modelScore(type.chosen)}</p>}
      <ol className="flex flex-wrap gap-x-3 text-xs" aria-label={`${type.label} steps`}>
        {steps.map((step) => (
          <li key={step.label} className={step.done ? "text-foreground" : "text-muted-foreground"}>
            {step.done ? "✓" : "○"} {step.label}
          </li>
        ))}
      </ol>
    </div>
  );
}
