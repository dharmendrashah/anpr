import { useState } from "react";
import { Copy, KeyRound } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

/** A device token, shown once. The hub keeps only its hash, so there is no second chance. */
export function TokenNotice({ device, token, onDone }: { device: string; token: string; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <Alert>
      <KeyRound />
      <AlertTitle>Token for {device}</AlertTitle>
      <AlertDescription className="space-y-2">
        <p>Copy it now. It is not shown again. The installer asks for it.</p>
        <div className="flex items-center gap-2">
          <code className="min-w-0 flex-1 break-all rounded bg-muted px-2 py-1 text-xs">{token}</code>
          <Button type="button" size="sm" variant="outline" onClick={() => void navigator.clipboard.writeText(token).then(() => setCopied(true))}>
            <Copy />
            {copied ? "Copied" : "Copy"}
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={onDone}>
            Done
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  );
}
