import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatExact } from "@/lib/datetime";

import type { Server } from "./fleetApi";
import { type ReportToken, useGetReportTokensQuery, useIssueReportTokenMutation, useRevokeReportTokensMutation } from "./reportTokensApi";

const ENDED: Record<ReportToken["ended"], string> = {
  "": "live",
  rotated: "replaced",
  revoked: "revoked",
  unconfirmed: "revoked (no report within 7 days)",
  retired: "retired (server out of service)",
};

function when(value: string | null): string {
  return value ? formatExact(value) : "never";
}

const IN_SERVICE = new Set(["provisioned", "ready", "maintenance"]);

/**
 * The server's report tokens: key ids and dates for every server reader. Holders of servers.secrets may issue, rotate
 * and revoke; until tokens are delivered over SSH, the server lets only an Owner issue or rotate, and each action asks
 * for a fresh authenticator code. A new token is shown once, in a dialog; closing it drops the token from memory.
 */
export function ReportTokens({ server, canChange }: { server: Server; canChange: boolean }) {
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
    toast.success("Report tokens revoked.");
  }

  return (
    <section aria-labelledby="tokens-heading" className="space-y-3 border-t border-ui-line pt-4">
      <h3 id="tokens-heading" className="text-base font-semibold text-ui-ink">Report token</h3>
      {isLoading && <p className="text-sm text-ui-ink-muted">Loading…</p>}
      {isError && <p className="text-sm text-ui-ink-muted">The report tokens could not be loaded.</p>}
      {!isLoading && !isError && tokens.length === 0 && <p className="text-sm text-ui-ink-muted">No report token yet: the server sends no reports.</p>}
      {tokens.length > 0 && (
        <ul className="divide-y divide-ui-line text-sm" aria-label="Report tokens">
          {tokens.map((token) => (
            <li key={token.key_id} className="py-2">
              <code dir="ltr">{token.key_id}</code> · {ENDED[token.ended]}
              {token.replaces && !token.revoked_at ? " · waiting for its first report" : ""}
              <span className="block text-xs text-ui-ink-muted">
                Issued {when(token.created_at)} · last report {when(token.last_used_at)}
                {token.revoked_at ? ` · ended ${when(token.revoked_at)}` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
      <FormError message={error ? describeApiError(error) : null} />
      {canChange && (
        <div className="flex flex-wrap gap-2">
          {usable && live.length === 0 && (
            <Button type="button" variant="outline" size="sm" disabled={issuing.isLoading} onClick={() => run("issue")}>Issue token</Button>
          )}
          {usable && live.length === 1 && (
            <Button type="button" variant="outline" size="sm" disabled={issuing.isLoading} onClick={() => run("rotate")}>Rotate token</Button>
          )}
          {live.length > 0 && (
            <Button type="button" variant="outline" size="sm" disabled={revoking.isLoading} onClick={() => setConfirmRevoke(true)}>Revoke</Button>
          )}
        </div>
      )}
      <Dialog open={confirmRevoke} onOpenChange={setConfirmRevoke}>
        {confirmRevoke && (
          <DialogContent className="sm:max-w-[525px]">
            <DialogHeader><DialogTitle>Revoke the report tokens of {server.label}?</DialogTitle></DialogHeader>
            <DialogDescription>
              Every live token of this server stops working at once. Its reports are refused until a new token is
              installed, and it shows as silent. Use it when a token may be stolen.
            </DialogDescription>
            <DialogFooter>
              <Button type="button" variant="destructive" disabled={revoking.isLoading} onClick={revokeAll}>Revoke tokens</Button>
            </DialogFooter>
          </DialogContent>
        )}
      </Dialog>
      <Dialog open={Boolean(shown)} onOpenChange={(open) => { if (!open) issuing.reset(); }}>
        {shown && (
          <DialogContent className="sm:max-w-[625px]">
            <DialogHeader><DialogTitle>New report token for {server.label}</DialogTitle></DialogHeader>
            <DialogDescription>
              Shown once. Install it on the server now, as the agent's token; it cannot be shown again. Do not paste it
              into chat, email or tickets. If it is lost, rotate.
            </DialogDescription>
            <code dir="ltr" className="block break-all rounded border border-ui-line bg-ui-sunken p-3 text-sm" aria-label="New report token">{shown}</code>
            <DialogFooter>
              <Button type="button" onClick={() => issuing.reset()}>I have installed it</Button>
            </DialogFooter>
          </DialogContent>
        )}
      </Dialog>
    </section>
  );
}
