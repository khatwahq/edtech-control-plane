import { Download } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";

/**
 * Recovery codes, shown once (SECURITY_AND_PERMISSIONS.md §5.2). They live only in this component's memory; the
 * download is a file built in memory, offered once. Nothing is written to browser storage.
 */
export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const [downloaded, setDownloaded] = useState(false);
  const [stored, setStored] = useState(false);

  function download() {
    const text = `Control Plane recovery codes. Each works once.\n\n${codes.join("\n")}\n`;
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "control-plane-recovery-codes.txt";
    anchor.click();
    URL.revokeObjectURL(url);
    setDownloaded(true);
  }

  return (
    <div className="space-y-4">
      <p className="text-label text-ink-muted-on-soft">
        Store these codes somewhere safe, offline. Each one signs you in once if you lose your authenticator. They
        will not be shown again.
      </p>
      <ol className="grid grid-cols-2 gap-2 rounded-control border border-border bg-surface-soft p-3 font-mono text-label" aria-label="Recovery codes">
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ol>
      <Button variant="secondary" className="w-full" onClick={download} disabled={downloaded}>
        <Download className="h-4 w-4" aria-hidden="true" />
        {downloaded ? "Downloaded" : "Download once"}
      </Button>
      <label className="flex items-center gap-2 text-label text-ink">
        <input type="checkbox" checked={stored} onChange={(event) => setStored(event.target.checked)} />
        I have stored my recovery codes
      </label>
      <Button className="w-full" disabled={!stored} onClick={onDone}>
        Continue
      </Button>
    </div>
  );
}
