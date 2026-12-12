import type { JobRecord } from "../api/types.gen";

/** After training stops, the new model is measured on the golden set and saved. */
export const FINISHING_SECONDS = 120;
/** Starting the machine, installing the software and preparing the data, before the first epoch. */
export const STARTUP_SECONDS = 240;

const seconds = (from: string, to: string): number => (Date.parse(to) - Date.parse(from)) / 1000;

export interface Estimate {
  stage: string;
  done: number;
  total: number;
  percent: number;
  secondsPerStep: number | null;
  elapsedSeconds: number;
  remainingSeconds: number | null;
  finishAt: Date | null;
}

/** Progress and expected finish of a running job. `now` is passed in so the maths can be tested. */
export function estimate(job: JobRecord, now: Date): Estimate | null {
  if (job.status !== "running" || job.started_at === null) return null;
  const elapsedSeconds = Math.max(0, seconds(job.started_at, now.toISOString()));
  const progress = job.progress;
  if (progress === null || progress.step === 0) {
    return {
      stage: "preparing", done: 0, total: 0, percent: 0, secondsPerStep: null,
      elapsedSeconds, remainingSeconds: null, finishAt: null,
    };
  }
  const spent = Math.max(1, seconds(progress.stage_started_at, progress.updated_at));
  const secondsPerStep = spent / progress.step;
  const remaining = secondsPerStep * (progress.total - progress.step) + FINISHING_SECONDS;
  // the last report may be a little old: take that time off what is left
  const sinceReport = Math.max(0, seconds(progress.updated_at, now.toISOString()));
  const remainingSeconds = Math.max(FINISHING_SECONDS / 2, remaining - sinceReport);
  return {
    stage: progress.stage,
    done: progress.step,
    total: progress.total,
    percent: Math.round((progress.step / progress.total) * 100),
    secondsPerStep,
    elapsedSeconds,
    remainingSeconds,
    finishAt: new Date(now.getTime() + remainingSeconds * 1000),
  };
}

export function formatDuration(totalSeconds: number): string {
  const s = Math.round(totalSeconds);
  if (s < 60) return `${s} s`;
  const minutes = Math.round(s / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/**
 * How long a new training run will take, from what the last finished run of the same task took.
 * Without one, a typical figure is used (about 20 s per epoch on the cloud GPU).
 */
export function estimateTrainingSeconds(
  jobs: readonly JobRecord[],
  task: string,
  epochs: number,
  kind: "train" | "train_ocr" | "train_digits" = "train",
): number {
  const finder = kind === "train";
  const typicalPerEpoch = finder ? 20 : 3; // a reader's epochs are short
  const last = jobs.find(
    (j) => j.kind === kind && j.status === "succeeded" && (!finder || j.params["task"] === task) &&
      typeof j.params["epochs"] === "number" && j.started_at !== null && j.finished_at !== null,
  );
  if (last?.started_at && last.finished_at) {
    const lastEpochs = Number(last.params["epochs"]);
    const floor = finder ? 5 : 0.5; // seconds: a run cannot be quicker than this per epoch
    const perEpoch = Math.max(floor, (seconds(last.started_at, last.finished_at) - STARTUP_SECONDS - FINISHING_SECONDS) / lastEpochs);
    return STARTUP_SECONDS + perEpoch * epochs + FINISHING_SECONDS;
  }
  return STARTUP_SECONDS + typicalPerEpoch * epochs + FINISHING_SECONDS;
}
