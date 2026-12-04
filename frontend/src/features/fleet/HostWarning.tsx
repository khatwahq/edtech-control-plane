import { TriangleAlert } from "lucide-react";

/** Why the address and the host-key fingerprint matter: shown wherever they can be changed. */
export function HostWarning() {
  return (
    <div role="note" className="flex items-start gap-2 rounded-control border border-warning bg-warning-soft p-3 text-label text-ink">
      <TriangleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
      <div className="space-y-1">
        <p className="font-medium">These two fields decide where deployments go.</p>
        <p>
          Deployments will connect to this address and trust only a machine that proves this SSH host key. A wrong
          address sends a client&apos;s platform to the wrong machine; a wrong fingerprint makes the panel trust a machine
          that is not this server. Check both on the server itself (for example in the provider&apos;s console) before
          saving. The fingerprint is public information, not a secret.
        </p>
      </div>
    </div>
  );
}
