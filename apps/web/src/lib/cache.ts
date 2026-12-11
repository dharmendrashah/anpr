/** Small in-memory caches for the capture screens, so moving around does not fetch again. */

// Hub picture links last 30 minutes and the hub hands out one for up to 15, so 10 here keeps 25 in all.
export const FRESH_MS = 10 * 60 * 1000;

export class TtlCache<V> {
  private readonly entries = new Map<string, { at: number; value: V }>();

  constructor(
    private readonly ttlMs: number = FRESH_MS,
    private readonly now: () => number = Date.now,
  ) {}

  get(key: string): V | undefined {
    const found = this.entries.get(key);
    if (found === undefined) return undefined;
    if (this.now() - found.at > this.ttlMs) {
      this.entries.delete(key);
      return undefined;
    }
    return found.value;
  }

  age(key: string): number | undefined {
    const found = this.entries.get(key);
    return found === undefined ? undefined : this.now() - found.at;
  }

  set(key: string, value: V): void {
    this.entries.set(key, { at: this.now(), value });
  }

  clear(): void {
    this.entries.clear();
  }
}

const links = new TtlCache<string>();
export const details = new TtlCache<unknown>();
export const pages = new TtlCache<unknown>();

/**
 * The picture link to use for a capture. The hub signs a new link on every request, and the browser
 * only reuses a picture it already has when the link is the same, so the first link seen is kept
 * for a while. The list thumbnail and the popup then share one download.
 */
export function stableLink(id: string, url: string | null): string | null {
  if (url === null) return null;
  const kept = links.get(id);
  if (kept !== undefined) return kept;
  links.set(id, url);
  return url;
}

export function preload(url: string | null): void {
  if (url !== null && typeof Image !== "undefined") new Image().src = url;
}

export function clearCaches(): void {
  links.clear();
  details.clear();
  pages.clear();
}
