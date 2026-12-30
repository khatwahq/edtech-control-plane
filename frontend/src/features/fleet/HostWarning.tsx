import { TriangleAlert } from "lucide-react";

import { useBoardText } from "@/pages/designV2/useBoardText";

/** Why the address and the host-key fingerprint matter: shown wherever they can be changed. */
export function HostWarning() {
  const tx = useBoardText();
  return (
    <div role="note" className="flex items-start gap-2.5 rounded-lg bg-warn-tint px-3.5 py-3 text-[13px] leading-[1.65] text-t2">
      <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-1 size-4 flex-none text-warn-text" />
      <div className="flex min-w-0 flex-col gap-1">
        <p className="m-0 font-medium text-t1">{tx("These two fields decide where deployments go.")}</p>
        <p className="m-0">{tx("A wrong address sends a client's platform to the wrong machine. A wrong fingerprint makes the panel trust a machine that is not this server. Check both on the server itself, for example in the provider's console. The fingerprint is public, not a secret.")}</p>
      </div>
    </div>
  );
}
