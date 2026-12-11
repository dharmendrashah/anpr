import { Button } from "@/components/ui/button";
import type { QueueStats, Summary } from "../lib/reviewTimer";

const seconds = (ms: number): string => (ms / 1000).toFixed(1);

function range(summary: Summary): string {
  return `${seconds(summary.median)} s (${seconds(summary.lower)} to ${seconds(summary.upper)})`;
}

interface Props {
  stats: QueueStats;
  onReset: () => void;
}

/** How fast this person is working in the open queue. Shown for this browser tab only. */
export function PaceStats({ stats, onReset }: Props) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground" data-testid="pace">
      <span>Your pace in this tab: {stats.count} saved</span>
      {stats.typing ? (
        <>
          <span>typing median {range(stats.typing)}</span>
          {stats.latency && <span>wait after save {range(stats.latency)}</span>}
        </>
      ) : (
        <span>too few images yet</span>
      )}
      {stats.fullEditor > 0 && <span>{stats.fullEditor} typed in the full editor</span>}
      {stats.idle > 0 && <span>{stats.idle} left open too long, not counted</span>}
      {stats.count > 0 && (
        <Button type="button" variant="ghost" size="sm" className="h-6 px-2 text-xs" onClick={onReset}>
          Reset
        </Button>
      )}
    </div>
  );
}
