import type { CheckItem } from "../api/types.gen";

/** The pictures still to answer, one at a time. All steps are pure: the hook holds the state. */
export interface Queue {
  current: CheckItem | null;
  waiting: readonly CheckItem[];
  /** Answered, skipped or frozen: never shown again in this visit. */
  gone: ReadonlySet<string>;
  answered: number;
  skipped: number;
  frozen: number;
  /** What the hub counted at the last read, less what was answered since: an answered picture leaves the hub's list. */
  total: number | null;
}

export const EMPTY_QUEUE: Queue = { current: null, waiting: [], gone: new Set(), answered: 0, skipped: 0, frozen: 0, total: null };

/** Reference and exam pictures cannot be changed. */
export const isFrozen = (item: CheckItem): boolean => item.exam || item.golden;

/** The picture a person can answer about: it needs its saved picture. */
export const hasPicture = (item: CheckItem): boolean => item.image_id !== null;

const advance = (queue: Queue): Queue => {
  const [next, ...rest] = queue.waiting;
  return { ...queue, current: next ?? null, waiting: rest };
};

/** Add what the hub sent. Items seen before are ignored; frozen ones are counted and left out. */
export function admit(queue: Queue, items: readonly CheckItem[], total: number): Queue {
  const known = new Set(seen(queue));
  const gone = new Set(queue.gone);
  const fresh: CheckItem[] = [];
  let frozen = queue.frozen;
  for (const item of items) {
    if (known.has(item.id)) continue;
    known.add(item.id);
    if (isFrozen(item)) {
      gone.add(item.id);
      frozen += 1;
    } else if (hasPicture(item)) {
      fresh.push(item);
    } else {
      gone.add(item.id);
    }
  }
  const grown = { ...queue, gone, frozen, total, waiting: [...queue.waiting, ...fresh] };
  return grown.current ? grown : advance(grown);
}

/** Every id the queue already holds or has finished with. */
export function seen(queue: Queue): ReadonlySet<string> {
  const ids = new Set([...queue.gone, ...queue.waiting.map((item) => item.id)]);
  if (queue.current) ids.add(queue.current.id);
  return ids;
}

/** The shown picture was answered. */
export function answered(queue: Queue): Queue {
  if (!queue.current) return queue;
  return advance({ ...queue, gone: new Set(queue.gone).add(queue.current.id), answered: queue.answered + 1, total: queue.total === null ? null : queue.total - 1 });
}

/** The shown picture is left for later in this visit. */
export function skipped(queue: Queue): Queue {
  if (!queue.current) return queue;
  return advance({ ...queue, gone: new Set(queue.gone).add(queue.current.id), skipped: queue.skipped + 1 });
}

/** The shown picture cannot be answered here (changed elsewhere, not found). It is not counted as skipped. */
export function dropped(queue: Queue): Queue {
  if (!queue.current) return queue;
  return advance({ ...queue, gone: new Set(queue.gone).add(queue.current.id) });
}

/** Take back the last answer: that picture is shown again, and the one shown goes back to waiting. */
export function restored(queue: Queue, item: CheckItem): Queue {
  const gone = new Set(queue.gone);
  gone.delete(item.id);
  const waiting = queue.current ? [queue.current, ...queue.waiting] : queue.waiting;
  return { ...queue, gone, current: item, waiting, answered: Math.max(0, queue.answered - 1), total: queue.total === null ? null : queue.total + 1 };
}

/** About how many are left to answer. Null when the hub's count has not been read. */
export function leftCount(queue: Queue): number | null {
  if (queue.total === null) return null;
  return Math.max(0, queue.total - queue.frozen - queue.skipped);
}

/** Ask the hub for more when fewer than this many are waiting after the shown one. */
export const LOOKAHEAD = 3;
export const needsMore = (queue: Queue): boolean => queue.waiting.length < LOOKAHEAD;
