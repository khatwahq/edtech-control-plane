import { TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { useBoardText } from "@/pages/designV2/useBoardText";

/** A note inside a sheet or a card: a bold line and the sentence under it; the amber one is a warning. */
export function SheetNote({ warn, title, children }: { warn?: boolean; title: string; children: ReactNode }) {
  return (
    <div role="note" className={warn ? "flex items-start gap-2.5 rounded-lg bg-warn-tint px-3.5 py-3 text-warn-text" : "flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-t2"}>
      {warn && <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 flex-none" />}
      <div className="flex min-w-0 flex-col gap-1 text-[12.5px] leading-[1.65]"><p className={warn ? "m-0 font-semibold" : "m-0 font-semibold text-t1"}>{title}</p><p className="m-0">{children}</p></div>
    </div>
  );
}

/** Why the address and the host-key fingerprint matter: shown wherever they can be changed. */
export function HostWarning() {
  const tx = useBoardText();
  return (
    <SheetNote warn title={tx("These two fields decide where deployments go.")}>
      {tx("Deployments will connect to this address and trust only a machine that proves this SSH host key. A wrong address sends a client's platform to the wrong machine; a wrong fingerprint makes the panel trust a machine that is not this server. Check both on the server itself (for example in the provider's console) before saving. The fingerprint is public information, not a secret.")}
    </SheetNote>
  );
}
