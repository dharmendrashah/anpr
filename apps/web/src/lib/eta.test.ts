import { describe, expect, it } from "vitest";
import type { JobRecord } from "../api/types.gen";
import { estimate, estimateTrainingSeconds, FINISHING_SECONDS, formatDuration, STARTUP_SECONDS } from "./eta";

const job = (over: Partial<JobRecord> = {}): JobRecord => ({
  id: "j", kind: "train", status: "running", params: { task: "plate", epochs: 40 },
  created_at: "2026-12-05T20:28:00Z", started_at: "2026-12-05T20:29:23Z", finished_at: null,
  message: "", result: {}, progress: null, attempts: 1, launched_at: null, ...over,
});

describe("estimate", () => {
  it("says the job is still preparing before the first epoch", () => {
    const e = estimate(job(), new Date("2026-12-05T20:31:23Z"));
    expect(e?.stage).toBe("preparing");
    expect(e?.elapsedSeconds).toBe(120);
    expect(e?.finishAt).toBeNull();
  });

  it("works out the pace and the finish time from the epochs done so far", () => {
    // 27 of 40 epochs in 540 s: 20 s each, 13 left = 260 s, plus the golden-set measuring
    const progress = {
      stage: "training", step: 27, total: 40,
      stage_started_at: "2026-12-05T20:33:00Z", updated_at: "2026-12-05T20:42:00Z",
    };
    const now = new Date("2026-12-05T20:42:00Z");
    const e = estimate(job({ progress }), now);
    expect(e?.secondsPerStep).toBe(20);
    expect(e?.percent).toBe(68);
    expect(e?.remainingSeconds).toBe(260 + FINISHING_SECONDS);
    expect(e?.finishAt?.toISOString()).toBe(new Date(now.getTime() + (260 + FINISHING_SECONDS) * 1000).toISOString());
  });

  it("takes off the time since the last report", () => {
    const progress = {
      stage: "training", step: 10, total: 40,
      stage_started_at: "2026-12-05T20:30:00Z", updated_at: "2026-12-05T20:33:20Z",
    };
    const fresh = estimate(job({ progress }), new Date("2026-12-05T20:33:20Z"));
    const later = estimate(job({ progress }), new Date("2026-12-05T20:33:50Z"));
    expect((fresh?.remainingSeconds ?? 0) - (later?.remainingSeconds ?? 0)).toBe(30);
  });

  it("never promises less than a minute for measuring and saving", () => {
    const progress = {
      stage: "training", step: 40, total: 40,
      stage_started_at: "2026-12-05T20:30:00Z", updated_at: "2026-12-05T20:50:00Z",
    };
    const e = estimate(job({ progress }), new Date("2026-12-05T20:55:00Z"));
    expect(e?.remainingSeconds).toBe(FINISHING_SECONDS / 2);
  });

  it("has nothing to say about a job that is not running", () => {
    expect(estimate(job({ status: "queued", started_at: null }), new Date())).toBeNull();
    expect(estimate(job({ status: "succeeded" }), new Date())).toBeNull();
  });
});

describe("estimateTrainingSeconds", () => {
  it("scales the last run of the same task to the new number of epochs", () => {
    // last run: 40 epochs in 1,000 s, of which 360 s was start-up and measuring: 16 s per epoch
    const last = job({ status: "succeeded", started_at: "2026-12-05T20:00:00Z", finished_at: "2026-12-05T20:16:40Z" });
    expect(estimateTrainingSeconds([last], "plate", 20)).toBe(STARTUP_SECONDS + 16 * 20 + FINISHING_SECONDS);
  });

  it("falls back to a typical pace when nothing has run yet, and ignores other tasks", () => {
    const other = job({ status: "succeeded", params: { task: "truck_front", epochs: 30 }, finished_at: "2026-12-05T21:00:00Z" });
    expect(estimateTrainingSeconds([other], "plate", 30)).toBe(STARTUP_SECONDS + 20 * 30 + FINISHING_SECONDS);
  });
});

describe("the plate reader's estimate", () => {
  it("uses a short typical epoch and its own history, not the detectors'", () => {
    expect(estimateTrainingSeconds([], "plate", 100, "train_ocr")).toBe(STARTUP_SECONDS + 3 * 100 + FINISHING_SECONDS);
    const detector = job({ status: "succeeded", started_at: "2026-12-05T20:00:00Z", finished_at: "2026-12-05T21:00:00Z" });
    expect(estimateTrainingSeconds([detector], "plate", 10, "train_ocr")).toBe(STARTUP_SECONDS + 30 + FINISHING_SECONDS);
    const reader = job({ kind: "train_ocr", status: "succeeded", params: { epochs: 100 }, started_at: "2026-12-05T20:00:00Z", finished_at: "2026-12-05T20:10:00Z" });
    // 600 s in all, 360 s of it start-up and measuring: 2.4 s per epoch
    expect(estimateTrainingSeconds([reader], "plate", 50, "train_ocr")).toBeCloseTo(STARTUP_SECONDS + 2.4 * 50 + FINISHING_SECONDS);
  });
});

describe("the digit reader's estimate", () => {
  it("is as short as the other reader's, and uses only its own runs", () => {
    expect(estimateTrainingSeconds([], "plate_digits", 30, "train_digits")).toBe(STARTUP_SECONDS + 3 * 30 + FINISHING_SECONDS);
    const finder = job({ kind: "train", status: "succeeded", params: { task: "plate", epochs: 30 }, started_at: "2026-12-05T20:00:00Z", finished_at: "2026-12-05T21:00:00Z" });
    expect(estimateTrainingSeconds([finder], "plate_digits", 30, "train_digits")).toBe(STARTUP_SECONDS + 3 * 30 + FINISHING_SECONDS);
  });
});

describe("formatDuration", () => {
  it("reads naturally", () => {
    expect(formatDuration(45)).toBe("45 s");
    expect(formatDuration(5 * 60)).toBe("5 min");
    expect(formatDuration(95 * 60)).toBe("1 h 35 min");
  });
});
