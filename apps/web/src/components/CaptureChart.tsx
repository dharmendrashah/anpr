import { useState, type KeyboardEvent } from "react";
import { Link, useNavigate } from "react-router";
import type { VehicleCounts } from "../api/types.gen";
import { SEGMENTS, UNREAD, confirmedLine, longDay, notRead, shortDay } from "../lib/analytics";

export interface Bar {
  day: string;
  partial: boolean;
  counts: VehicleCounts;
  href: string; // the capture list for this day
}

const SLOT = 44; // wide enough to tap on a phone
const BAR = 28;
const LEFT = 34;
const TOP = 12;
const PLOT = 170;
const AXIS = 34;
const PATTERN = "cap-pattern-";

/** The next round number at or above `value`, so the axis ends on a number a person would write. */
export function niceMax(value: number): number {
  if (value <= 4) return 4;
  const step = 10 ** Math.floor(Math.log10(value));
  for (const multiple of [1, 2, 2.5, 5, 10]) if (multiple * step >= value) return multiple * step;
  return 10 * step;
}

type Pattern = (typeof SEGMENTS)[number]["pattern"] | typeof UNREAD.pattern;

/** The fill for a part of a bar. Colour alone never tells parts apart: each has its own pattern too. */
const fillFor = (pattern: Pattern, token: string) => (pattern === "solid" || pattern === "light" ? `var(${token})` : pattern === "outline" ? "none" : `url(#${PATTERN}${pattern})`);

function Patterns() {
  const line = (token: string, children: React.ReactNode, id: string, size = 6, turn = 0) => (
    <pattern id={`${PATTERN}${id}`} width={size} height={size} patternUnits="userSpaceOnUse" patternTransform={`rotate(${turn})`}>
      <rect width={size} height={size} fill="var(--background)" />
      <g stroke={`var(${token})`} fill={`var(${token})`} strokeWidth={2}>
        {children}
      </g>
    </pattern>
  );
  return (
    <defs>
      {line("--cap-unknown", <line x1="0" y1="0" x2="0" y2="6" />, "lines", 6, 45)}
      {line("--cap-refused", <circle cx="3" cy="3" r="1.4" stroke="none" />, "dots")}
      {line("--cap-error", <path d="M0 0H6M0 0V6" fill="none" />, "cross")}
    </defs>
  );
}

/** A small square in a part's colour and pattern, for the names beside the chart. Needs the chart's patterns on the page. */
export function Swatch({ token, pattern }: { token: string; pattern: Pattern }) {
  return (
    <svg width="14" height="14" aria-hidden="true" className="shrink-0">
      <rect x="1" y="1" width="12" height="12" rx="2" fill={fillFor(pattern, token)} stroke={`var(${token})`} strokeWidth={pattern === "outline" ? 1.5 : 1} strokeDasharray={pattern === "outline" ? "3 2" : undefined} />
    </svg>
  );
}

export function CaptureChart({ bars }: { bars: Bar[] }) {
  const navigate = useNavigate();
  const [chosen, setChosen] = useState<number | null>(null);
  const [focused, setFocused] = useState(false);
  const last = bars.length - 1;
  const at = Math.min(chosen ?? last, last);
  const bar = bars[at];
  const top = niceMax(Math.max(...bars.map((b) => b.counts.seen)));
  const width = LEFT + bars.length * SLOT;
  const ticks = top % 2 === 0 ? [0, top / 2, top] : [0, top];
  const y = (count: number) => TOP + PLOT - (count / top) * PLOT;

  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const moves: Record<string, number> = { ArrowLeft: at - 1, ArrowRight: at + 1, Home: 0, End: last };
    const next = moves[event.key];
    if (next !== undefined) {
      event.preventDefault();
      setChosen(Math.max(0, Math.min(last, next)));
    } else if ((event.key === "Enter" || event.key === " ") && bar) {
      event.preventDefault();
      navigate(bar.href);
    }
  };

  if (!bar) return null;
  const total = bars.reduce((sum, b) => sum + b.counts.seen, 0);
  return (
    <div className="space-y-2">
      <div className="overflow-x-auto">
        <div
          role="group"
          tabIndex={0}
          aria-label="Vehicles per day. Left and right arrows move between days, Enter opens the captures of that day."
          onKeyDown={onKey}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          className="rounded-md focus-visible:outline-2 focus-visible:outline-ring"
          style={{ minWidth: width, maxWidth: width * 2 }}
        >
          <svg viewBox={`0 0 ${width} ${TOP + PLOT + AXIS}`} role="img" aria-label={`${bars.length} days, ${total} vehicles seen`} className="block w-full select-none" fontSize="10">
            <Patterns />
            {ticks.map((tick) => (
              <g key={tick}>
                <line x1={LEFT} x2={width} y1={y(tick)} y2={y(tick)} stroke="currentColor" strokeOpacity={0.15} />
                <text x={LEFT - 4} y={y(tick) + 3} textAnchor="end" fill="currentColor" fillOpacity={0.7}>
                  {tick}
                </text>
              </g>
            ))}
            {bars.map((b, i) => {
              const x = LEFT + i * SLOT + (SLOT - BAR) / 2;
              let floor = 0;
              const parts = SEGMENTS.map((segment) => {
                const count = b.counts[segment.key];
                const rect = { segment, count, from: floor };
                floor += count;
                return rect;
              });
              const unread = notRead(b.counts);
              const selected = i === at;
              return (
                <g key={b.day} data-testid={`bar-${b.day}`} className="cursor-pointer" onClick={() => navigate(b.href)}>
                  <rect x={LEFT + i * SLOT} y={0} width={SLOT} height={TOP + PLOT + AXIS} fill="transparent" />
                  {selected && focused && <rect x={LEFT + i * SLOT + 1} y={1} width={SLOT - 2} height={TOP + PLOT + AXIS - 2} rx={4} fill="none" stroke="currentColor" strokeWidth={1.5} />}
                  {parts.map(({ segment, count, from }) =>
                    count === 0 ? null : <rect key={segment.key} x={x} y={y(from + count)} width={BAR} height={(count / top) * PLOT} fill={fillFor(segment.pattern, segment.token)} stroke={`var(${segment.token})`} strokeWidth={0.75} />,
                  )}
                  {unread > 0 && <rect x={x + 0.75} y={y(floor + unread)} width={BAR - 1.5} height={(unread / top) * PLOT} fill="none" stroke={`var(${UNREAD.token})`} strokeWidth={1.5} strokeDasharray="3 2" />}
                  <text x={LEFT + i * SLOT + SLOT / 2} y={TOP + PLOT + 14} textAnchor="middle" fill="currentColor" fontWeight={selected ? 700 : 400}>
                    {shortDay(b.day)}
                  </text>
                  {b.partial && (
                    <text x={LEFT + i * SLOT + SLOT / 2} y={TOP + PLOT + 26} textAnchor="middle" fill="currentColor" fillOpacity={0.7}>
                      so far
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        </div>
      </div>
      <p aria-live="polite" className="text-sm" data-testid="chart-readout">
        <span className="font-medium">
          {longDay(bar.day)}
          {bar.partial ? " so far" : ""}:
        </span>{" "}
        {bar.counts.seen} seen, {bar.counts.read} read, {confirmedLine(bar.counts)}.{" "}
        <Link to={bar.href} className="underline underline-offset-2 focus-visible:outline-2">
          Open these captures
        </Link>
      </p>
    </div>
  );
}
