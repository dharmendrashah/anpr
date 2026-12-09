import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";

type Values = Record<string, string>;

export interface QueryOptions {
  /** Replace the history entry instead of adding one: for typing in a search box. */
  replace?: boolean;
}

/**
 * A page's filters, kept in the address bar. Every value has a default, a value equal to its default
 * is left out of the URL, and changing any filter sends the list back to its first page. Give every
 * new page its filters through this hook and it gets shareable links for free.
 *
 * `defaults` must be a constant (declared outside the component).
 */
export function useQueryState<T extends Values>(
  defaults: T,
  options: { resetsPage?: keyof T } = {},
): [T, (patch: Partial<T>, how?: QueryOptions) => void] {
  const [params, setParams] = useSearchParams();

  const values = useMemo(() => {
    const read: Values = {};
    for (const key of Object.keys(defaults)) read[key] = params.get(key) ?? (defaults[key] as string);
    return read as T;
  }, [params, defaults]);

  const set = useCallback(
    (patch: Partial<T>, how: QueryOptions = {}) => {
      setParams(
        (previous) => {
          const next = new URLSearchParams(previous);
          for (const [key, value] of Object.entries(patch)) {
            if (value === undefined || value === "" || value === defaults[key]) next.delete(key);
            else next.set(key, value);
          }
          const page = options.resetsPage;
          if (page !== undefined && !(page in patch)) next.delete(page as string);
          return next;
        },
        { replace: how.replace ?? false },
      );
    },
    [setParams, defaults, options.resetsPage],
  );

  return [values, set];
}

/** A value from the URL that must be one of `allowed`, else the fallback. Garbage in a pasted link
 *  must not become a request the hub refuses. */
export function oneOf<T extends string>(value: string, allowed: readonly T[], fallback: T): T {
  return (allowed as readonly string[]).includes(value) ? (value as T) : fallback;
}

/** A whole number of at least `min` from the URL, else the fallback. */
export function wholeNumber(value: string, fallback: number, min = 0): number {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed >= min ? parsed : fallback;
}

/** The current filters as a query string for a link to another page (empty values are dropped). */
export function toQueryString(values: Values, defaults: Values = {}): string {
  const parts = Object.entries(values)
    .filter(([key, value]) => value !== "" && value !== defaults[key])
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`);
  return parts.length ? `?${parts.join("&")}` : "";
}
