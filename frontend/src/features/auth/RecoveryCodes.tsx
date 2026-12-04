import { useState } from "react";

import { Button } from "@/components/ui/button";

/**
 * Recovery codes, shown once (SECURITY_AND_PERMISSIONS.md §5.2). They live only in this component's memory. The panel
 * offers no download or copy button (the no-export rule): the person writes them down or copies them by hand.
 * Nothing is written to browser storage.
 */
export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const [stored, setStored] = useState(false);

  return (
    <div className="space-y-4">
      <p className="text-label text-ink-muted-on-soft">
        Write these codes down, or copy them by hand to somewhere safe and offline. Each one signs you in once if you
        lose your authenticator. They will not be shown again.
      </p>
      <ol className="grid grid-cols-2 gap-2 rounded-control border border-border bg-surface-soft p-3 font-mono text-label" aria-label="Recovery codes">
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ol>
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
