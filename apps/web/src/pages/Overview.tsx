import { useEffect, useState } from "react";
import type { Stats } from "../api/types.gen";
import { useApi } from "../ApiContext";

export function Overview() {
  const api = useApi();
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.stats().then(setStats, (e: unknown) => setError(e instanceof Error ? e.message : "failed"));
  }, [api]);

  if (error) return <p role="alert" className="text-red-300">{error}</p>;
  if (!stats) return <p className="text-slate-400">Loading…</p>;

  const { images, champions } = stats;
  return (
    <div className="space-y-6">
      <section>
        <h2 className="mb-2 text-lg font-medium">Images</h2>
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <Tile label="Total" value={images.total} />
          <Tile label="Golden (human-checked test set)" value={images.golden} />
          <Tile label="AI audit waiting" value={images.audit_pending} />
          {Object.entries(images.by_status).map(([status, count]) => (
            <Tile key={status} label={status.replace("_", " ")} value={count} />
          ))}
        </dl>
        {images.golden === 0 && (
          <p className="mt-3 rounded bg-amber-900/50 p-3 text-sm text-amber-100">
            No golden set yet. Review images and add some to the golden set: no model can be promoted
            to champion without it.
          </p>
        )}
      </section>
      <section>
        <h2 className="mb-2 text-lg font-medium">Champion models</h2>
        <ul className="space-y-1 text-sm">
          {Object.entries(champions).map(([task, champion]) => (
            <li key={task}>
              <strong>{task}</strong>:{" "}
              {champion
                ? `${champion.id}${champion.map50_95 === null ? " (not measured on the golden set)" : ` (mAP50-95 ${champion.map50_95.toFixed(3)})`}`
                : "none"}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function Tile({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded bg-slate-800 p-3">
      <dt className="text-xs capitalize text-slate-400">{label}</dt>
      <dd className="text-2xl font-semibold">{value}</dd>
    </div>
  );
}
