import { type FormEvent, useEffect, useState } from "react";
import { Check, X } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DatePicker } from "@/components/ui/date-picker";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FormField, TextAreaControl, TextControl } from "@/components/ui/form-field";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { useMe } from "@/features/auth/useMe";
import { REFUSAL_TEXT } from "@/features/deployments/codes";
import { describeApiError } from "@/lib/api/errorMessages";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { isOwner } from "../hostRules";
import { type ClientDetail } from "../fleetApi";
import { useT } from "@/i18n";
import { describePurgeCode } from "@/features/deployments/codes";
import { type DemoPurge, useGetGoLiveQuery, useGoLiveMutation } from "./goLiveApi";

/** What each check says, in words (the codes are the backend's `golive.checklist`). */
const CHECKS: Record<string, string> = {
  golive_client_not_active: "The client is active",
  client_busy: "No deployment is unfinished or unclear",
  golive_no_server: "The client has a server in service",
  golive_server_unproven: "Every server has a verified, signed deployment from UAT",
  offsite_backup_missing: "Every server has an off-site backup from the last 26 hours",
};

/** The refusals of the go-live API in words (the deployment codes where they already say it; the two that mean something else here). */
const GO_LIVE_TEXT: Record<string, string> = {
  already_live: REFUSAL_TEXT.already_live!,
  golive_client_not_active: REFUSAL_TEXT.golive_client_not_active!,
  golive_no_server: REFUSAL_TEXT.golive_no_server!,
  golive_server_unproven: REFUSAL_TEXT.golive_server_unproven!,
  offsite_backup_missing: REFUSAL_TEXT.offsite_backup_missing!,
  client_busy: "A deployment of this client is unfinished or unclear. Settle it before the client goes live.",
  golive_running: "Go live is already running for this client: its servers are removing the demo data.",
  confirmation_mismatch: REFUSAL_TEXT.confirmation_mismatch!,
  owner_required: "Only an Owner may go live without an off-site backup.",
  permission_denied: "You do not hold the permission to take this client live.",
};

const isRunning = (purge: DemoPurge | null | undefined) => purge?.state === "queued" || purge?.state === "running";

/** While the servers remove their demo data (go live has started, the client is not live yet). */
function PurgeProgress({ purge, tx, onClose }: { purge: DemoPurge; tx: (en: string) => string; onClose: () => void }) {
  const { language } = useT();
  return (
    <div className="flex flex-col gap-4" role="status">
      <div className="flex items-center gap-2.5 text-[13.5px] text-t1"><Spinner />{tx("Removing the demo data from the client's servers…")}</div>
      <p className="m-0 text-[13px] leading-[1.6] text-t3">{tx("The client goes live when every server has finished. You can close this window; nothing is lost.")}</p>
      <ul className="m-0 flex list-none flex-col rounded-lg bg-soft p-0 px-3.5">
        {purge.servers.map((row, index) => (
          <li key={row.server} className={`flex min-h-[38px] items-center gap-2.5 text-[13px] ${index ? "border-t border-line" : ""}`}>
            <span className="font-mono text-[12.5px] text-t1">{row.label}</span>
            <span className="ms-auto text-t3">{row.failure_code ? describePurgeCode(row.failure_code, language) : tx(row.state === "done" ? "Done" : row.state === "failed" ? "Failed" : "Working")}</span>
          </li>
        ))}
      </ul>
      <DialogFooter><Button type="button" variant="ghost" onClick={onClose}>{tx("Close")}</Button></DialogFooter>
    </div>
  );
}

/**
 * Take a client from UAT to Live, once (backend deployments.golive). The person types the client's slug, records the UAT
 * sign-off (date and note) and sees the checks as the server runs them. A failed off-site backup check can be waived by
 * an Owner alone, with a written reason; the badge on the hub then stays. The server decides every one of these again,
 * and asks for a fresh authenticator code (step-up clients.go_live) when the request is sent.
 */
function refusalText(error: unknown, tx: (en: string) => string): string {
  const code = (error as { code?: string } | null)?.code;
  return tx(code && Object.hasOwn(GO_LIVE_TEXT, code) ? GO_LIVE_TEXT[code]! : describeApiError(error));
}

export function GoLiveDialog({ client, onClose }: { client: ClientDetail; onClose: () => void }) {
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const owner = isOwner(me);
  const [started, setStarted] = useState(false);
  const [poll, setPoll] = useState(0);
  const state = useGetGoLiveQuery(client.id, { pollingInterval: poll });
  const [goLive, saving] = useGoLiveMutation();
  const [confirm, setConfirm] = useState("");
  const [day, setDay] = useState("");
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const [waive, setWaive] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const checks = state.currentData?.checklist ?? [];
  const failing = checks.filter((check) => !check.ok);
  const waivable = failing.filter((check) => check.owner_may_override); // the checks an Owner may waive, as the server says
  const backupFails = waivable.length > 0;
  const blocked = failing.some((check) => !check.owner_may_override);
  const needsWaiver = backupFails && !blocked;
  const ready = confirm === client.slug && Boolean(day) && note.trim().length > 0
    && !blocked && (!needsWaiver || (owner && waive && reason.trim().length > 0));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || saving.isLoading) return;
    setError(null);
    const result = await goLive({
      clientId: client.id, confirm, signed_off_on: day, signoff_note: note.trim(),
      ...(needsWaiver ? { override_reason: reason.trim() } : {}),
    });
    if (result.error) { setError(result.error); return; }
    // the server answers 202: go live has only STARTED (the servers remove the demo data first). Live only when the record exists.
    if (result.data?.record) { toast.success(tx("Client is live")); onClose(); return; }
    toast.success(tx("Go live started"));
    setStarted(true);
  }

  const latest = state.currentData?.demo_purge ?? null;
  const running = isRunning(latest);
  const live = Boolean(state.currentData?.record);
  // poll while a go-live is running (also when the window is opened in the middle of one); stop when it ends either way
  useEffect(() => { setPoll(running || (started && !live && latest?.state !== "failed") ? 3000 : 0); }, [running, started, live, latest?.state]);
  useEffect(() => {
    if (started && live) { toast.success(tx("Client is live")); onClose(); }
  }, [started, live]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="w-[560px] max-w-full rounded-[14px] border border-line-panel bg-raised p-6">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold text-t1">{tx("Go live")} · {client.name}</DialogTitle>
          <DialogDescription className="text-[13px] leading-[1.6] text-t3">
            {tx("This moves the client from UAT to Live. It happens once and is recorded in the audit log.")}
          </DialogDescription>
        </DialogHeader>
        {state.error ? <QueryError title={tx("The checks could not be loaded")} error={state.error} retry={() => state.refetch()} /> : !state.currentData ? <Spinner /> : (
          running ? <PurgeProgress purge={latest!} tx={tx} onClose={onClose} /> :
          <form onSubmit={submit} className="flex flex-col gap-4">
            {latest?.state === "failed" && (
              <p role="alert" className="m-0 rounded-lg bg-bad-tint p-3 text-[13px] leading-[1.6] text-bad">
                {tx("The last go-live stopped: the demo data could not be removed from a server. The client is still in UAT. You can try again.")}
                {latest.failure_code ? <> {describePurgeCode(latest.failure_code, language)}</> : null}
              </p>
            )}
            <ul aria-label={tx("Checks")} className="m-0 flex list-none flex-col rounded-lg bg-soft p-0 px-3.5">
              {checks.map((check, index) => (
                <li key={check.code} className={`flex min-h-[38px] items-center gap-2.5 text-[13px] ${index ? "border-t border-line" : ""}`}>
                  {check.ok
                    ? <Check aria-label={tx("Passed")} strokeWidth={1.75} className="size-3.5 text-ok-text" />
                    : <X aria-label={tx("Failed")} strokeWidth={1.75} className="size-3.5 text-bad" />}
                  <span className={check.ok ? "text-t2" : "text-t1"}>{tx(CHECKS[check.code] ?? check.code)}</span>
                </li>
              ))}
            </ul>
            <div className="grid grid-cols-[180px_minmax(0,1fr)] gap-4">
              <FormField label={tx("UAT sign-off date")} required><DatePicker value={day} onChange={setDay} aria-label={tx("UAT sign-off date")} /></FormField>
              <FormField label={tx("Sign-off note")} required help={tx("Who signed off and how.")}>
                <TextControl maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} />
              </FormField>
            </div>
            {needsWaiver && (
              <div role="group" aria-label={tx("Off-site backup waiver")} className="flex flex-col gap-3 rounded-lg border border-warn-tint bg-warn-tint p-3.5">
                <p className="m-0 text-[13px] leading-[1.6] text-warn-text">
                  {owner
                    ? tx("There is no recent off-site backup. As an Owner you may go live anyway, with a written reason. The client is then marked until a backup exists.")
                    : tx("There is no recent off-site backup. Only an Owner may go live without one.")}
                </p>
                {owner && (
                  <>
                    <label className="flex items-center gap-2 text-[13px] text-t1">
                      <Checkbox checked={waive} onCheckedChange={(value) => setWaive(value === true)} />
                      {tx("Go live without an off-site backup")}
                    </label>
                    {waive && (
                      <FormField label={tx("Reason")} required>
                        <TextAreaControl rows={2} maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
                      </FormField>
                    )}
                  </>
                )}
              </div>
            )}
            <FormField label={`${tx("Type the client's slug to confirm")}: ${client.slug}`} required>
              <TextControl mono dir="ltr" autoComplete="off" value={confirm} onChange={(event) => setConfirm(event.target.value)} />
            </FormField>
            {Boolean(error) && <p role="alert" className="m-0 text-[13px] text-bad">{refusalText(error, tx)}</p>}
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={onClose}>{tx("Cancel")}</Button>
              <Button type="submit" disabled={!ready} loading={saving.isLoading}>{tx("Go live")}</Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
