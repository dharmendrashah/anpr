import { Link } from "react-router";
import type { PassedSummary } from "../api/types.gen";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { checkLink } from "../lib/check";
import { formatMs } from "../lib/edge";
import { agreed, headline, modelName, type Versions } from "../lib/passed";

/** The totals over every capture in the period: how long each model took and how often the backend agreed with it. */
export function PassedTotals({ summary, versions, period }: { summary: PassedSummary; versions: Versions; period: string }) {
  const notFound = summary.answered - summary.exact - summary.partial;
  const timed = [
    { name: "Backend check (not a model)", step: summary.steps.backend },
    { name: "Whole pass", step: summary.steps.whole },
  ];
  return (
    <div className="space-y-2">
      <p className="text-base font-medium">{headline(summary.exact, summary.partial, summary.steps, period)}</p>
      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Model</TableHead>
              <TableHead className="text-right">Backend answered</TableHead>
              <TableHead className="text-right">Backend agreed</TableHead>
              <TableHead className="text-right">Typical time</TableHead>
              <TableHead className="text-right">Slow case</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {summary.models.map((row) => (
              <TableRow key={`${row.task}:${row.model_id}`}>
                <TableCell>{modelName(row, versions)}</TableCell>
                <TableCell className="text-right tabular-nums">{row.answered}</TableCell>
                <TableCell className="text-right tabular-nums">{agreed(row)}</TableCell>
                <TableCell className="text-right tabular-nums">{formatMs(row.times.median_ms)}</TableCell>
                <TableCell className="text-right tabular-nums">{formatMs(row.times.p95_ms)}</TableCell>
              </TableRow>
            ))}
            {timed.map(({ name, step }) => (
              <TableRow key={name}>
                <TableCell>{name}</TableCell>
                <TableCell className="text-right">–</TableCell>
                <TableCell className="text-right">–</TableCell>
                <TableCell className="text-right tabular-nums">{formatMs(step.median_ms)}</TableCell>
                <TableCell className="text-right tabular-nums">{formatMs(step.p95_ms)}</TableCell>
              </TableRow>
            ))}
            {summary.models.length === 0 && (
              <TableRow>
                <TableCell colSpan={5} className="py-6 text-center text-sm text-muted-foreground">
                  No captures in this period.
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      <p className="text-sm text-muted-foreground">
        Typical time: half the captures were faster. Slow case: 95 in 100 were faster. Backend agreed: exact matches out of the captures the
        backend answered, so compare releases on the same gate and do not read it as accuracy.
      </p>
      <p className="text-sm text-muted-foreground">
        <Link to={checkLink("gate", { view: "all", backend: "found" })} className="underline underline-offset-2">
          {summary.partial} partial matches
        </Link>
        , {notFound} where the backend found no vehicle or refused, {summary.no_answer} with no answer from the backend.
        {summary.checked > 0 &&
          ` A person checked ${summary.checked} of the exact matches; ${summary.checked_not_front} were marked not a front.`}
      </p>
    </div>
  );
}
