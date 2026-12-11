import type { GateUpdate, SoftwareVersion } from "../api/types.gen";
import { VERSION_PATTERN, compareVersions } from "./releases";

export const LEAVE = "";
export const FOLLOW = "follow-stable";

/** What the select shows for a gate: its saved choice. */
export function choiceOf(gate: GateUpdate): string {
  if (gate.follow_stable) return FOLLOW;
  return gate.target ?? LEAVE;
}

export function targetBody(choice: string): { target: string | null; follow_stable: boolean } {
  if (choice === FOLLOW) return { target: null, follow_stable: true };
  return { target: choice === LEAVE ? null : choice, follow_stable: false };
}

export function newestFirst(versions: SoftwareVersion[]): SoftwareVersion[] {
  return [...versions].sort((a, b) => compareVersions(b.version, a.version));
}

export function publishProblem(version: string, versions: SoftwareVersion[]): string | null {
  if (!VERSION_PATTERN.test(version)) return "Use three numbers such as 1.7.0";
  if (versions.some((v) => v.version === version)) return `${version} is already published`;
  return null;
}

const STATE_LABEL: Record<string, string> = {
  idle: "Up to date",
  updating: "Updating",
  done: "Updated",
  failed: "Failed",
  rolled_back: "Rolled back",
  needs_reinstall: "Needs a re-run of the installer",
};

export function stateLabel(state: string | null): string {
  if (state === null) return "No agent";
  return STATE_LABEL[state] ?? state;
}
