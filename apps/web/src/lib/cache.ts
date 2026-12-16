/** Small in-memory caches for the capture screens, so moving around does not fetch again. */

// Capture picture links are the same all day and last at least a day, so 10 minutes here is safe.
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
 * The picture link to use for a capture. The browser only reuses a picture it already has when the
 * link is the same. The hub gives a capture the same link all day, and changes it at midnight UTC,
 * so the first link seen is kept for a while here too: the list thumbnail and the popup then
 * share one download even when the day changes between them.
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
