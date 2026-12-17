import { Hourglass } from "lucide-react";
import { useEffect, useState } from "react";

import { ConfirmAction } from "@/components/ui/confirm-action";
import { useMe } from "@/features/auth/useMe";
import { formatExact } from "@/lib/datetime";

import { SelectableValue } from "./SelectableValue";
import { type Server, useRevertHostKeyMutation } from "./fleetApi";
import { holdActive, isOwner } from "./hostRules";

/** Re-renders when the hold's end passes, so the banner goes away on time without a reload. */
function useHoldActive(server: Server): boolean {
  const [, tick] = useState(0);
  const active = holdActive(server);
  const until = server.host_hold_until;
  useEffect(() => {
    if (!active || !until) return;
    const wait = new Date(until).getTime() - Date.now();
    const timer = setTimeout(() => tick((n) => n + 1), Math.min(Math.max(wait, 0) + 500, 2_147_483_647));
    return () => clearTimeout(timer);
  }, [active, until]);
  return active;
}

/**
 * While a change of the address or host key is on hold (design/phase-3.md §2.1): until when, in Cairo time, and the
 * new values against those a revert restores. Every server reader sees it; only an Owner gets "Revert", which asks for
 * a fresh authenticator code (the step-up dialog) and is checked again by the server.
 */
export function HostHold({ server }: { server: Server }) {
  const me = useMe();
  const [revert] = useRevertHostKeyMutation();
  const active = useHoldActive(server);
  if (!active) return null;
  const owner = isOwner(me);
  const rows = [
    { name: "Address", label: "Address", now: server.address, prior: server.host_prior_address ?? "" },
    { name: "Host-key fingerprint", label: "Fingerprint", now: server.ssh_host_key_fingerprint, prior: server.host_prior_fingerprint ?? "" },
  ];
  return (
    <section aria-labelledby="hold-heading" className="space-y-3 rounded-xl border border-ui-line bg-ui-warn-bg p-3 text-sm text-ui-warn">
      <div className="flex items-start gap-2">
        <Hourglass aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-warn" />
        <div className="space-y-1">
          <h3 id="hold-heading" className="font-semibold">Address or host key change on hold</h3>
          <p>
            Until <time dateTime={server.host_hold_until ?? undefined}>{formatExact(server.host_hold_until)}</time> (Cairo
            time) no deployment or other SSH job reaches this server.{" "}
            {owner
              ? "As an Owner you can revert to the values from before the hold."
              : "An Owner can revert to the values from before the hold until then."}
          </p>
        </div>
      </div>
      {rows.map((row) => (
        <div key={row.name} role="group" aria-label={row.name} className="space-y-1 rounded-2xl border border-ui-line bg-ui-card p-2 shadow-sm">
          <p className="font-medium">{row.name}</p>
          <dl className="grid grid-cols-[minmax(0,10rem)_minmax(0,1fr)] gap-x-2 gap-y-1">
            <dt className="text-ui-ink-soft">New (on hold)</dt>
            <dd className="min-w-0"><SelectableValue value={row.now} label={`New ${row.label.toLowerCase()}`} /></dd>
            <dt className="text-ui-ink-soft">Before the hold (a revert restores)</dt>
            <dd className="min-w-0"><SelectableValue value={row.prior} label={`Prior ${row.label.toLowerCase()}`} /></dd>
          </dl>
        </div>
      ))}
      {owner && (
        <ConfirmAction
          trigger="Revert"
          danger
          title={`Revert the address and host key of ${server.label}?`}
          confirmLabel="Revert now"
          success="Reverted. The hold has ended."
          description={
            <>
              <p>
                The address and fingerprint go back at once to the values from before the hold, and the hold ends.
                Every Owner is told, and the revert is recorded in the audit log.
              </p>
              <p>You will be asked for a fresh code from your authenticator app.</p>
            </>
          }
          version={server.version}
          run={async (version) => {
            const result = await revert({ id: server.id, version });
            // owner_required is shared with maintenance: say what it means here (the server's own sentence)
            if (result.error && (result.error as { code?: string }).code === "owner_required") {
              return { error: { ...result.error, code: undefined, message: "Only an Owner can revert a change of a server's address or host key." } };
            }
            return result;
          }}
        />
      )}
    </section>
  );
}
