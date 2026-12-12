import type { CheckItem } from "../api/types.gen";
import type { CheckQuery } from "../api/client";
import { hasPicture, isFrozen } from "./checkQueue";

/** The one call the loader needs from the API. */
export interface CheckSource {
  check(query: CheckQuery): Promise<{ total: number; items: CheckItem[] }>;
}

export type RunQueue = "missing";

/** The hub's question for each queue. Fronts with no close-or-far answer, gate captures only. */
export const QUEUE_QUERY: Record<RunQueue, CheckQuery> = {
  missing: { source: "gate", near: "unanswered", hours: 720 },
};

export const PAGE = 50;

export interface Batch {
  items: CheckItem[];
  total: number;
}

/**
 * Read from the start until a page holds something worth showing. Answered pictures leave the hub's
 * list, but skipped ones stay in it: a page of only seen, frozen or picture-less items moves on to
 * the next page, so they do not block it. Every page read is returned, so frozen ones get counted.
 */
export async function loadBatch(source: CheckSource, queue: RunQueue, gone: ReadonlySet<string>): Promise<Batch> {
  const items: CheckItem[] = [];
  for (let offset = 0; ; offset += PAGE) {
    const page = await source.check({ ...QUEUE_QUERY[queue], limit: PAGE, offset });
    items.push(...page.items);
    const useful = page.items.some((item) => !gone.has(item.id) && !isFrozen(item) && hasPicture(item));
    if (useful || offset + PAGE >= page.total || page.items.length === 0) return { items, total: page.total };
  }
}
