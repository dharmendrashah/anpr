import type { ModelTypeSummary } from "../api/types.gen";

/** What the gates run for one model: its version and release, or why nothing is. */
export function GatesCell({ type }: { type: ModelTypeSummary }) {
  if (!type.in_bundle) return <span className="text-muted-foreground">Not in a release. No gate runs it yet.</span>;
  if (type.on_gates === null) return <span className="text-muted-foreground">Nothing released</span>;
  const held = type.on_gates;
  return (
    <>
      <span className="font-medium">{held.model_version === null ? "a removed model" : `v${held.model_version}`}</span> in release {held.release}
      {type.chosen_not_released && <p className="text-xs text-amber-600">A newer model is chosen but not released.</p>}
    </>
  );
}
