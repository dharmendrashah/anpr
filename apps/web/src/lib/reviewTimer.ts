/**
 * A stopwatch for the review page. It keeps raw samples per queue so the quartiles can be worked
 * out, and it is separate from the page so the next page version carries it over.
 *
 * Two measures, in milliseconds:
 * - typing time: from the picture's load event to the save action;
 * - latency: from the save action to the next picture's load event.
 */

const STORAGE_KEY = "anpr-review-timer";
const KEEP = 200; // newest samples kept per queue
export const IDLE_MS = 120_000; // an image left open longer than this is not a typing sample
export const MIN_SAMPLES = 5;

/** Which screen the person typed on. */
export type Layout = "full editor" | "plate-only";

export interface Sample {
  typing: number;
  layout: Layout;
  /** Screen width in pixels, to tell phone samples from desktop ones. Null when unknown. */
  width: number | null;
}

interface QueueRecord {
  samples: Sample[];
  latency: number[];
  idle: number;
}

export interface Summary {
  count: number;
  median: number;
  lower: number;
  upper: number;
}

export interface QueueStats {
  typing: Summary | null;
  latency: Summary | null;
  idle: number;
  count: number;
  /** Samples typed in the full editor, since they take longer than the plate-only ones. */
  fullEditor: number;
}

/** What `stop` returns: the time to count if the save works out. */
export interface Ticket {
  id: string;
  at: number;
  typing: number;
  layout: Layout;
}

export interface Store {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

const isNumber = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);

function isSample(value: unknown): value is Sample {
  return (
    typeof value === "object" &&
    value !== null &&
    "typing" in value &&
    isNumber(value.typing) &&
    "layout" in value &&
    (value.layout === "full editor" || value.layout === "plate-only") &&
    "width" in value &&
    (value.width === null || isNumber(value.width))
  );
}

function isRecord(value: unknown): value is QueueRecord {
  return (
    typeof value === "object" &&
    value !== null &&
    "samples" in value &&
    Array.isArray(value.samples) &&
    value.samples.every(isSample) &&
    "latency" in value &&
    Array.isArray(value.latency) &&
    value.latency.every(isNumber) &&
    "idle" in value &&
    isNumber(value.idle)
  );
}

/** The value at fraction `p` of the sorted values, with a straight line between neighbours. */
function quantile(sorted: readonly number[], p: number): number {
  const at = (sorted.length - 1) * p;
  const low = Math.floor(at);
  const high = Math.ceil(at);
  const a = sorted[low] ?? 0;
  const b = sorted[high] ?? a;
  return a + (b - a) * (at - low);
}

/** Median and quartiles, or null while there are too few values to mean anything. */
export function summarise(values: readonly number[]): Summary | null {
  if (values.length < MIN_SAMPLES) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return {
    count: sorted.length,
    median: quantile(sorted, 0.5),
    lower: quantile(sorted, 0.25),
    upper: quantile(sorted, 0.75),
  };
}

const emptyRecord = (): QueueRecord => ({ samples: [], latency: [], idle: 0 });

export class ReviewTimer {
  private loadedId: string | null = null;
  private loadedAt = 0;
  private layout: Layout = "full editor";
  private fullEditorFor: string | null = null; // the person opened the full editor before the plate picture loaded
  private savedAt: number | null = null;
  private readonly counted = new Set<string>();

  constructor(
    private readonly clock: () => number,
    private readonly store: Store,
  ) {}

  /** The picture of image `id` can be read: typing starts, and a pending save's latency ends. */
  imageLoaded(id: string, queue: string, layout: Layout = "full editor"): void {
    if (this.loadedId === id) return;
    const now = this.clock();
    this.loadedId = id;
    this.layout = this.fullEditorFor === id ? "full editor" : layout;
    this.fullEditorFor = null;
    this.loadedAt = now;
    if (this.savedAt === null) return;
    const wait = now - this.savedAt;
    this.savedAt = null;
    this.update(queue, (record) => ({ ...record, latency: [...record.latency, wait].slice(-KEEP) }));
  }

  /** The person opened the full editor on the running image: the start time stays, the tag changes. */
  setLayout(id: string, layout: Layout): void {
    if (this.loadedId === id) this.layout = layout;
    else this.fullEditorFor = layout === "full editor" ? id : null;
  }

  /** The image was skipped or stepped back to: nothing is counted and no time carries over. */
  abandon(): void {
    this.loadedId = null;
    this.savedAt = null;
  }

  /** The save action happened for image `id`. Null when no picture load was seen for it. */
  stop(id: string): Ticket | null {
    if (this.loadedId !== id) return null;
    const now = this.clock();
    return { id, at: now, typing: now - this.loadedAt, layout: this.layout };
  }

  /**
   * The save worked out. Counts the sample unless the image was counted already (a Back then
   * a re-save is not a new sample), and starts the latency clock for the next picture.
   */
  commit(queue: string, ticket: Ticket | null, width: number | null): void {
    if (ticket === null) return;
    this.loadedId = null;
    if (this.counted.has(ticket.id)) return;
    this.counted.add(ticket.id);
    this.savedAt = ticket.at;
    this.update(queue, (record) =>
      ticket.typing > IDLE_MS
        ? { ...record, idle: record.idle + 1 }
        : {
            ...record,
            samples: [...record.samples, { typing: ticket.typing, layout: ticket.layout, width }].slice(-KEEP),
          },
    );
  }

  stats(queue: string): QueueStats {
    const record = this.read()[queue] ?? emptyRecord();
    return {
      typing: summarise(record.samples.map((sample) => sample.typing)),
      latency: summarise(record.latency),
      idle: record.idle,
      count: record.samples.length,
      fullEditor: record.samples.filter((sample) => sample.layout === "full editor").length,
    };
  }

  samples(queue: string): readonly Sample[] {
    return (this.read()[queue] ?? emptyRecord()).samples;
  }

  reset(queue: string): void {
    this.update(queue, emptyRecord);
    this.savedAt = null;
    this.counted.clear();
  }

  private read(): Record<string, QueueRecord> {
    const raw = this.store.getItem(STORAGE_KEY);
    if (raw === null) return {};
    try {
      const parsed: unknown = JSON.parse(raw);
      if (typeof parsed !== "object" || parsed === null) return {};
      return Object.fromEntries(Object.entries(parsed).filter((entry): entry is [string, QueueRecord] => isRecord(entry[1])));
    } catch {
      return {}; // a damaged value is dropped, the stopwatch starts again
    }
  }

  private update(queue: string, change: (record: QueueRecord) => QueueRecord): void {
    const all = this.read();
    all[queue] = change(all[queue] ?? emptyRecord());
    try {
      this.store.setItem(STORAGE_KEY, JSON.stringify(all));
    } catch {
      // storage full or blocked: the stopwatch loses this sample, the save must not fail
    }
  }
}

/** The stopwatch the review page uses: one per browser tab. */
export const reviewTimer = new ReviewTimer(() => performance.now(), sessionStorage);
