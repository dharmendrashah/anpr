import { toQueryString } from "./urlState";

/** The two ways to find a picture to check: what the gate sent, or the training pictures. */
export const SIDES = ["gate", "pictures"] as const;
export type Side = (typeof SIDES)[number];

export function parseSide(value: string | null): Side {
  return value === "pictures" ? "pictures" : "gate";
}

/** A link into the Check page. The side is always written, so a link says where it goes. */
export function checkLink(side: Side, values: Record<string, string> = {}): string {
  return `/check${toQueryString({ side, ...values })}`;
}
