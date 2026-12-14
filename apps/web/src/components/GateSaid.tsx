import { useState } from "react";
import type { EventView, PlateProposal } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Button } from "@/components/ui/button";
import { backendShort, handoverShort, MIN_PLATE_PX, percent, plateOf } from "../lib/captures";
import { formatMs } from "../lib/edge";

interface Props {
  event: EventView;
  /** Offered when the person wants to try the Gemini suggestion as the plate. */
  onUse: (plate: string) => void;
}

const written = (proposal: PlateProposal): string => `${proposal.digits ?? ""}${proposal.letters ?? ""}`;

/** What the gate and the backend said about the capture a picture came from. Never shown in a blind view. */
export function GateSaid({ event, onUse }: Props) {
  const api = useApi();
  const [proposal, setProposal] = useState<PlateProposal | null>(event.proposal);
  const [asking, setAsking] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const ask = async () => {
    setAsking(true);
    setProblem(null);
    try {
      setProposal((await api.proposePlate(event.id)).proposal);
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "could not ask");
    } finally {
      setAsking(false);
    }
  };
  const read = plateOf(event);
  const narrow = event.plate_width_px !== null && event.plate_width_px < MIN_PLATE_PX;
  const rows: [string, string][] = [
    ["Device read", read === null ? "No plate" : `${read}${event.ocr_confidence === null ? "" : ` (${percent(event.ocr_confidence)} sure)`}`],
    ["Backend", backendShort(event.verification)],
    ["Controller", handoverShort(event.handover)],
    ["Plate width", event.plate_width_px === null ? "not known" : `${event.plate_width_px} px${narrow ? ", narrow for letters" : ""}`],
    ["Work on the gate", formatMs(event.timings?.total_ms)],
    ["Release and software", `${event.release_version || "unknown"} · ${event.software_version || "unknown"}`],
    ["Camera settings", event.settings_version === null ? "not known" : `v${event.settings_version}`],
  ];
  return (
    <div className="space-y-2 rounded-md border p-3 text-sm" data-testid="gate-said">
      <p className="font-medium">The gate said</p>
      <table className="w-full">
        <tbody>
          {rows.map(([label, value]) => (
            <tr key={label} className="border-b last:border-0">
              <th scope="row" className="py-1 pr-2 text-left font-normal text-muted-foreground">
                {label}
              </th>
              <td className="py-1">{value}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div data-testid="gemini">
        {proposal?.readable && proposal.digits ? (
          <div className="flex flex-wrap items-center gap-2">
            <span>
              Gemini reads <span className="font-mono font-semibold">{written(proposal)}</span> ({percent(proposal.confidence)} sure)
            </span>
            <Button type="button" size="sm" variant="outline" onClick={() => onUse(written(proposal))}>
              Use this
            </Button>
          </div>
        ) : proposal ? (
          <span className="text-muted-foreground">Gemini cannot read this plate.</span>
        ) : asking ? (
          <span className="text-muted-foreground">Asking Gemini...</span>
        ) : (
          <Button type="button" size="sm" variant="outline" onClick={() => void ask()}>
            Ask Gemini to read it
          </Button>
        )}
        {problem && <p className="text-xs text-amber-700">{problem}</p>}
      </div>
    </div>
  );
}
