import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useApi } from "../ApiContext";
import { TokenNotice } from "../components/TokenNotice";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const ID = /^[A-Za-z0-9_-]{1,64}$/;

export function NewGate() {
  const api = useApi();
  const navigate = useNavigate();
  const [id, setId] = useState("");
  const [gate, setGate] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<{ id: string; token: string } | null>(null);

  const idProblem = id !== "" && !ID.test(id.trim()) ? "Use only letters, numbers, - and _ (no spaces)." : null;
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    try {
      const created = await api.createDevice({ id: id.trim(), gate: gate.trim() });
      setMade({ id: created.device.id, token: created.token });
    } catch (e) {
      setError(e instanceof Error ? e.message : "something went wrong");
    }
  };

  if (made) {
    return (
      <div className="max-w-2xl space-y-4">
        <TokenNotice device={made.id} token={made.token} onDone={() => navigate(`/gates/${encodeURIComponent(made.id)}`)} />
        <p className="text-sm">On the gate machine, run the installer and give it this token:</p>
        <code className="block break-all rounded bg-muted px-3 py-2 text-xs">curl -fsSL {window.location.origin}/install-edge.sh | sudo bash</code>
        <p className="text-sm text-muted-foreground">
          The gate shows as online here within a minute of starting. <Link to="/gates" className="underline">Back to the gates</Link>
        </p>
      </div>
    );
  }

  return (
    <form onSubmit={(e) => void submit(e)} className="max-w-xl space-y-4">
      <div className="space-y-2">
        <Label htmlFor="device-id">Device id</Label>
        <Input id="device-id" value={id} onChange={(e) => setId(e.target.value)} placeholder="gate-wb1-in" aria-invalid={idProblem !== null} />
        {idProblem && <p className="text-xs text-destructive">{idProblem}</p>}
      </div>
      <div className="space-y-2">
        <Label htmlFor="device-gate">Gate label</Label>
        <Input id="device-gate" value={gate} onChange={(e) => setGate(e.target.value)} placeholder="WB01 in" />
      </div>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={!id.trim() || !gate.trim() || idProblem !== null}>
          Add gate
        </Button>
        <Button asChild variant="ghost">
          <Link to="/gates">Cancel</Link>
        </Button>
      </div>
    </form>
  );
}
