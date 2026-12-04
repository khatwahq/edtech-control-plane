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
      <p className="text-sm text-gray-600">
        Write these codes down, or copy them by hand to somewhere safe and offline. Each one signs you in once if you
        lose your authenticator. They will not be shown again.
      </p>
      <ol className="grid grid-cols-2 gap-2 rounded-md border border-border bg-gray-50 p-3 font-mono text-sm" aria-label="Recovery codes">
        {codes.map((code) => (
          <li key={code}>{code}</li>
        ))}
      </ol>
      <label className="flex items-center gap-2 text-sm text-gray-900">
        <input type="checkbox" className="accent-primary" checked={stored} onChange={(event) => setStored(event.target.checked)} />
        I have stored my recovery codes
      </label>
      <Button className="w-full h-12 mt-2 transition-all duration-300 hover:scale-[1.02]" disabled={!stored} onClick={onDone}>
        Continue
      </Button>
    </div>
  );
}
