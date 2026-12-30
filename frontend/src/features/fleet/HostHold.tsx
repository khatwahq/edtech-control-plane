import { Hourglass } from "lucide-react";
import { useEffect, useState } from "react";

import { ConfirmAction } from "@/components/ui/confirm-action";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatExactIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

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
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const [revert] = useRevertHostKeyMutation();
  const active = useHoldActive(server);
  if (!active) return null;
  const owner = isOwner(me);
  const rows = [
    { name: "Address", now: server.address, prior: server.host_prior_address ?? "" },
    { name: "Fingerprint", now: server.ssh_host_key_fingerprint, prior: server.host_prior_fingerprint ?? "" },
  ];
  return (
    <section aria-labelledby="hold-heading" className="flex flex-col gap-3 rounded-xl bg-warn-tint px-3.5 py-3 text-[13px] leading-[1.65] text-t2">
      <div className="flex items-start gap-2.5">
        <Hourglass aria-hidden="true" strokeWidth={1.75} className="mt-1 size-4 flex-none text-warn-text" />
        <div className="flex min-w-0 flex-col gap-1">
          <h3 id="hold-heading" className="m-0 text-[13.5px] font-semibold text-t1">{fill("Address or host key change on hold")}</h3>
          <p className="m-0">
            {fill("No deployment reaches this server until {time}.", { time: formatExactIn(server.host_hold_until, language) })}{" "}
            {fill(owner ? "As an Owner you can revert to the values from before the hold." : "An Owner can revert to the values from before the hold until then.")}
          </p>
        </div>
      </div>
      {rows.map((row) => (
        <div key={row.name} role="group" aria-label={fill(row.name)} className="flex flex-col gap-1.5 rounded-lg bg-surface px-3.5 py-2.5">
          <p className="m-0 font-medium text-t1">{fill(row.name)}</p>
          <dl className="m-0 flex flex-col gap-1.5">
            <div className="flex flex-col gap-0.5"><dt className="text-[12px] text-t3">{fill("New (on hold)")}</dt><dd className="m-0"><SelectableValue value={row.now} label={fill(row.name)} /></dd></div>
            <div className="flex flex-col gap-0.5"><dt className="text-[12px] text-t3">{fill("Before the hold (a revert restores)")}</dt><dd className="m-0"><SelectableValue value={row.prior} label={fill(row.name)} /></dd></div>
          </dl>
        </div>
      ))}
      {owner && (
        <div>
          <ConfirmAction trigger={fill("Revert")} danger title={fill("Revert the address and host key of {name}?", { name: server.label })} confirmLabel={fill("Revert now")} success={fill("Reverted. The hold has ended.")}
            description={
              <>
                <p>{fill("The address and fingerprint go back at once to the values from before the hold, and the hold ends. Every Owner is told, and the revert is recorded in the audit log.")}</p>
                <p>{fill("You will be asked for a fresh code from your authenticator app.")}</p>
              </>
            }
            version={server.version}
            describe={(error) => fill(describeApiError(error))}
            run={async (version) => {
              const result = await revert({ id: server.id, version });
              // owner_required is shared with maintenance: say what it means here (the server's own sentence)
              if (result.error && (result.error as { code?: string }).code === "owner_required") {
                return { error: { ...result.error, code: undefined, message: "Only an Owner can revert a change of a server's address or host key." } };
              }
              return result;
            }}
          />
        </div>
      )}
    </section>
  );
}
