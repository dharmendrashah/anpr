import { toQueryString } from "./urlState";

/** Everything in one list, or the tools for one kind: what the gate sent, or the older pictures. */
export const SIDES = ["all", "gate", "pictures", "passed"] as const;
export type Side = (typeof SIDES)[number];

export function parseSide(value: string | null): Side {
  return value === "pictures" ? "pictures" : value === "gate" ? "gate" : value === "passed" ? "passed" : "all";
}

/** A link into the Check page. The side is always written, so a link says where it goes. */
export function checkLink(side: Side, values: Record<string, string> = {}): string {
  return `/check${toQueryString({ side, ...values })}`;
}
