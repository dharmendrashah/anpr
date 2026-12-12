import type { Measure } from "../api/types.gen";

const ROW = 34;
const LEFT = 150;
const WIDTH = 520;

/** The measures as paired bars. The axis starts near the lowest value so a small gap can be seen;
 *  the table beside it holds the exact numbers. The chosen model is hatched, so colour is not needed. */
export function MeasureChart({ measures }: { measures: Measure[] }) {
  const values = measures.flatMap((m) => [m.base, m.other]).filter((v): v is number => v !== null);
  if (values.length === 0) return null;
  const floor = Math.max(0, Math.floor((Math.min(...values) - 0.05) * 20) / 20);
  const x = (value: number) => ((Math.max(value, floor) - floor) / (1 - floor)) * (WIDTH - LEFT);
  const height = measures.length * ROW + 24;
  return (
    <svg role="img" aria-label="The two models side by side on each measure" viewBox={`0 0 ${WIDTH} ${height}`} className="w-full max-w-xl">
      <defs>
        <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="6" height="6" className="fill-muted" />
          <line x1="0" y1="0" x2="0" y2="6" className="stroke-muted-foreground" strokeWidth="2" />
        </pattern>
      </defs>
      {measures.map((m, i) => (
        <g key={m.label} transform={`translate(0 ${i * ROW})`}>
          <text x={0} y={18} className="fill-foreground text-[11px]">{m.label}</text>
          {m.base !== null && <rect x={LEFT} y={4} height={10} width={Math.max(x(m.base), 1)} fill="url(#hatch)" />}
          {m.other !== null && <rect x={LEFT} y={16} height={10} width={Math.max(x(m.other), 1)} className={m.worse ? "fill-destructive" : "fill-primary"} />}
        </g>
      ))}
      <text x={LEFT} y={height - 4} className="fill-muted-foreground text-[10px]">
        Axis starts at {unitText(floor, measures)}
      </text>
    </svg>
  );
}

function unitText(floor: number, measures: Measure[]): string {
  return measures[0]?.unit === "percent" ? `${Math.round(floor * 100)}%` : floor.toFixed(2);
}
