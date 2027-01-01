import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatExactIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { Server } from "./fleetApi";
import { type ReportToken, useGetReportTokensQuery, useIssueReportTokenMutation, useRevokeReportTokensMutation } from "./reportTokensApi";
import { Code, Part } from "./sheetParts";

const ENDED: Record<ReportToken["ended"], string> = {
  "": "live",
  rotated: "replaced",
  revoked: "revoked",
  unconfirmed: "revoked (no report within 7 days)",
  retired: "retired (server out of service)",
};

const IN_SERVICE = new Set(["provisioned", "ready", "maintenance"]);

/**
 * The server's report tokens: key ids and dates for every server reader. Holders of servers.secrets may issue, rotate
 * and revoke; until tokens are delivered over SSH, the server lets only an Owner issue or rotate, and each action asks
 * for a fresh authenticator code. A new token is shown once, in a dialog; closing it drops the token from memory.
 */
export function ReportTokens({ server, canChange }: { server: Server; canChange: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { data, isLoading, isError } = useGetReportTokensQuery(server.id);
  const [issue, issuing] = useIssueReportTokenMutation();
  const [revoke, revoking] = useRevokeReportTokensMutation();
  const [error, setError] = useState<unknown>(null);
  const [confirmRevoke, setConfirmRevoke] = useState(false);
  const tokens = data?.results ?? [];
  const live = tokens.filter((token) => !token.revoked_at);
  const shown = issuing.data?.token;
  const usable = !server.archived_at && IN_SERVICE.has(server.status);

  async function run(action: "issue" | "rotate") {
    setError(null);
    const result = await issue({ serverId: server.id, action });
    if (result.error) setError(result.error);
  }

  async function revokeAll() {
    setError(null);
    const result = await revoke(server.id);
    setConfirmRevoke(false);
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success(fill("Report tokens revoked."));
  }

  const at = (value: string | null) => (value ? formatExactIn(value, language) : fill("never"));
  return (
    <Part id="tokens" title={fill("Report token")}>
      {isLoading && <p className="m-0 text-[13px] text-t3">{fill("Loading…")}</p>}
      {isError && <p className="m-0 text-[13px] text-t2">{fill("The report tokens could not be loaded.")}</p>}
      {!isLoading && !isError && tokens.length === 0 && <p className="m-0 text-[13px] text-t2">{fill("No report token yet: the server sends no reports.")}</p>}
      {tokens.length > 0 && (
        <ul className="m-0 flex list-none flex-col p-0 text-[13px] text-t1" aria-label={fill("Report tokens")}>
          {tokens.map((token) => (
            <li key={token.key_id} className="flex flex-col gap-0.5 border-t border-line py-2.5 first:border-t-0 first:pt-0">
              <span><Code>{token.key_id}</Code> · {fill(ENDED[token.ended])}{token.replaces && !token.revoked_at ? ` · ${fill("waiting for its first report")}` : ""}</span>
              <span className="text-[12px] text-t3">
                {fill("Issued {time}", { time: at(token.created_at) })} · {fill("last report {time}", { time: at(token.last_used_at) })}
                {token.revoked_at ? ` · ${fill("ended {time}", { time: at(token.revoked_at) })}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
      <FormError message={error ? fill(describeApiError(error)) : null} />
      {canChange && (
        <div className="flex flex-wrap gap-2 empty:hidden">
          {usable && live.length === 0 && (
            <Button type="button" variant="secondary" size="sm" disabled={issuing.isLoading} onClick={() => run("issue")}>{fill("Issue token")}</Button>
          )}
          {usable && live.length === 1 && (
            <Button type="button" variant="secondary" size="sm" disabled={issuing.isLoading} onClick={() => run("rotate")}>{fill("Rotate token")}</Button>
          )}
          {live.length > 0 && (
            <Button type="button" variant="danger" size="sm" disabled={revoking.isLoading} onClick={() => setConfirmRevoke(true)}>{fill("Revoke")}</Button>
          )}
        </div>
      )}
      <Dialog open={confirmRevoke} onOpenChange={setConfirmRevoke}>
        {confirmRevoke && (
          <DialogContent size="form">
            <DialogHeader><DialogTitle>{fill("Revoke the report tokens of {name}?", { name: server.label })}</DialogTitle></DialogHeader>
            <DialogDescription>
              {fill("Every live token of this server stops working at once. Its reports are refused until a new token is installed, and it shows as silent. Use it when a token may be stolen.")}
            </DialogDescription>
            <DialogFooter>
              <Button type="button" variant="dangerConfirm" disabled={revoking.isLoading} onClick={revokeAll}>{fill("Revoke tokens")}</Button>
            </DialogFooter>
          </DialogContent>
        )}
      </Dialog>
      <Dialog open={Boolean(shown)} onOpenChange={(open) => { if (!open) issuing.reset(); }}>
        {shown && (
          <DialogContent size="form">
            <DialogHeader><DialogTitle>{fill("New report token for {name}", { name: server.label })}</DialogTitle></DialogHeader>
            <DialogDescription>
              {fill("Shown once. Install it on the server now, as the agent's token; it cannot be shown again. Do not paste it into chat, email or tickets. If it is lost, rotate.")}
            </DialogDescription>
            <code dir="ltr" className="block break-all rounded-lg bg-soft px-3 py-2.5 font-mono text-[12.5px] text-t1" aria-label={fill("New report token")}>{shown}</code>
            <DialogFooter>
              <Button type="button" onClick={() => issuing.reset()}>{fill("I have installed it")}</Button>
            </DialogFooter>
          </DialogContent>
        )}
      </Dialog>
    </Part>
  );
}
