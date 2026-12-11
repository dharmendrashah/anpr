import type { Health } from "../api/types.gen";
import { Badge } from "@/components/ui/badge";
import { HEALTH_LABEL } from "../lib/agent";

const VARIANT: Record<Health["status"], "default" | "secondary" | "destructive"> = { green: "default", amber: "secondary", red: "destructive" };

export function DeviceHealthBadge({ health }: { health: Health }) {
  return <Badge variant={VARIANT[health.status]}>{HEALTH_LABEL[health.status]}</Badge>;
}
