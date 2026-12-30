import { Hourglass } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useMe } from "@/features/auth/useMe";
import { useCancelSigningRequestMutation } from "@/features/packages/signerApi";
import { refusalText } from "@/features/packages/refusals";
import { fileVersionText } from "@/features/packages/words";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { requestStepUp } from "@/lib/api/stepUp";
import { formatClock, formatExactIn } from "@/lib/datetime";
import { useT } from "@/i18n";
import { type FilledText, useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "./fleetApi";
import { isOwner } from "./hostRules";
import { CLIENT_STATUS_LABELS, labelOf } from "./labels";
import { type Suspension, useApproveSuspensionMutation, useChangeSuspensionMutation, useGetSuspensionQuery } from "./suspensionApi";
import { SUSPENSION_STATE_TEXT, suspendRefusalText } from "./suspensionCodes";

type Variant = "success" | "orange" | "secondary" | "destructive";

function statusVariant(status: string): Variant {
  return status === "active" ? "success" : status === "suspended" ? "orange" : "secondary";
}

const PENDING = ["suspension_pending", "unsuspension_pending"];
const APPROVE_PURPOSE = "features.suspend_approve";
/** The suspend hold's length when the server does not say (FEATURES_SUSPEND_HOLD_MINUTES' default). */
const SUSPEND_HOLD_MINUTES = 15;

/** A suspend in the signer's hold: the one request a second Owner may approve now (owner, 17 Dec). */
function heldSuspend(state: Suspension): NonNullable<Suspension["request"]> | null {
  const row = state.request;
  return row && row.kind === "suspend" && row.state === "held" ? row : null;
}

/**
 * The client's status badge (PR 3i): "Suspended", "Suspension pending" or "Un-suspension pending" from the
 * suspension's state (the server's files and reports), else the plain status. Until the state is read, or when it
 * cannot be, the plain status shows.
 */
export function ClientStatusBadge({ client }: { client: Pick<ClientDetail, "id" | "status"> }) {
  const tx = useBoardText();
  const { currentData: state } = useGetSuspensionQuery(client.id, { skip: client.status === "archived" });
  if (state && state.client === client.id && PENDING.includes(state.state)) {
    return <Badge variant="destructive">{tx(SUSPENSION_STATE_TEXT[state.state])}</Badge>;
  }
  return <Badge variant={statusVariant(client.status)}>{tx(labelOf(CLIENT_STATUS_LABELS, client.status))}</Badge>;
}

/** Why the suspension is not done yet, in words, from the state the server computed. */
function pendingReasons(state: Suspension, tx: FilledText, language: "en" | "ar"): string[] {
  const row = state.request;
  const suspend = state.state === "suspension_pending";
  const settle = tx(suspend ? "Suspend the client again to settle it." : "Un-suspend the client again to settle it.");
  const lines: string[] = [];
  if (!row) {
    lines.push(tx(suspend
      ? "The status says suspended, but no suspended features file is installed and none was asked for. Suspend the client to settle it."
      : "A suspended features file is still installed although the client is active. Un-suspend the client to settle it."));
  } else if (row.state === "pending") {
    lines.push(tx("The features file waits for the signer."));
  } else if (row.state === "held" && row.kind === "suspend") {
    lines.push(tx(row.approved
      ? "Another Owner approved it: the signer signs it now, then sends it to the servers."
      : "Every Owner was told. Any Owner may cancel it; another Owner (not the one who asked) may approve it now."));
  } else if (row.state === "held") {
    lines.push(tx("The features file is held by the signer until {time} (Cairo time). Every Owner was told; any Owner may cancel it.", { time: formatExactIn(row.hold_ends_at, language) }));
  } else if (row.state === "refused") {
    lines.push(`${tx("The signer refused the file:")} ${tx(refusalText(row.refusal))} ${settle}`);
  } else if (row.state === "cancelled") {
    lines.push(`${tx("An Owner cancelled the file before it was signed.")} ${settle}`);
  } else if (state.servers === 0) {
    lines.push(tx("The client has no server in service to install the file."));
  } else if (state.file?.state === "failed") {
    lines.push(tx(suspend
      ? "Version {version} failed: no server holds it. Suspend the client again to sign a new one."
      : "Version {version} failed: no server holds it. Un-suspend the client again to sign a new one.", { version: fileVersionText(state.file.version, language) }));
  } else {
    lines.push(tx("Version {version} is installed on {installed} of {servers} server(s) in service. The panel sends it again every hour until each one has installed it.",
      { version: state.file ? fileVersionText(state.file.version, language) : "—", installed: state.servers_installed, servers: state.servers }));
  }
  if (state.servers_disagreeing.length) {
    const servers = state.servers_disagreeing.join(language === "ar" ? "، " : ", ");
    const one = state.servers_disagreeing.length === 1;
    lines.push(tx(suspend
      ? one ? "{servers} reports not suspended." : "{servers} report not suspended."
      : one ? "{servers} reports still suspended." : "{servers} report still suspended.", { servers }));
  }
  return lines;
}

/**
 * The note under the client's details while a suspension or un-suspension is pending (design/phase-3.md §4.4): it is
 * done only when every server in service installed the file (and says so itself, once servers report it). When the
 * state cannot be read, it says that: a missing note would read as "nothing is pending".
 */
export function SuspensionNote({ clientId }: { clientId: string }) {
  const tx = useFilledBoardText();
  const { language } = useT();
  const { currentData: state, isError, error, refetch } = useGetSuspensionQuery(clientId);
  if (!state && isError) return <QueryError compact title={tx("Could not load the client's suspension")} error={error} retry={refetch} />;
  if (!state || !PENDING.includes(state.state)) return null;
  const held = heldSuspend(state);
  const [before, after] = tx("Suspension waits until {time} (Cairo)", { time: "\n" }).split(/[\u2068]?\n[\u2069]?/);
  return (
    <section role="status" aria-label={tx(SUSPENSION_STATE_TEXT[state.state])} className="space-y-1 rounded-xl bg-warn-tint p-3 text-sm text-t1">
      <div className="flex items-start gap-2">
        <Hourglass aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-warn-text" />
        <div className="min-w-0 space-y-1 break-words">
          <h4 className="font-semibold">{tx(SUSPENSION_STATE_TEXT[state.state])}</h4>
          {held && !held.approved && (
            <p className="font-medium">
              {before}<time dateTime={held.hold_ends_at ?? undefined}>{held.hold_ends_at ? formatClock(held.hold_ends_at) : "—"}</time>{after}
            </p>
          )}
          {pendingReasons(state, tx, language).map((line) => <p key={line}>{line}</p>)}
          <p className="text-t2">{tx("A critical alert stays open until it is done.")}</p>
        </div>
      </div>
      {held && !held.approved && <HoldActions clientId={clientId} row={held} />}
    </section>
  );
}

/**
 * A held suspend's two buttons (owner, 17 Dec): "Approve now" for an Owner who did not ask for it (a fresh code
 * first, then a confirm), and "Cancel" for any Owner (a confirm, then a fresh code). The one who asked is told why
 * they cannot approve. The server and then the signer check everything again.
 */
function HoldActions({ clientId, row }: { clientId: string; row: NonNullable<Suspension["request"]> }) {
  const tx = useBoardText();
  const me = useMe();
  const owner = isOwner(me);
  const [cancel] = useCancelSigningRequestMutation();
  if (!owner && !row.requested_by_me) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 ps-6 pt-1">
      {owner && !row.requested_by_me && <ApproveNow clientId={clientId} requestId={row.id} />}
      {owner && (
        <ConfirmAction
          trigger="Cancel"
          danger
          title="Cancel this suspension?"
          confirmLabel="Cancel the suspension"
          success="Cancelled. Nothing will be signed for this suspension."
          description={
            <>
              <p>{tx("The signer never signs this suspension, and the client keeps its features. Every Owner can see it was cancelled, and it is recorded in the audit log.")}</p>
              <p>{tx("You will be asked for a fresh code from your authenticator app.")}</p>
            </>
          }
          version={0}
          run={async () => {
            const result = await cancel(row.id);
            const code = (result.error as { code?: string } | undefined)?.code;
            if (code === "owner_required") return { error: { ...result.error, code: undefined, message: "Only an Owner can cancel a held suspension." } };
            if (code === "not_cancellable") return { error: { ...result.error, code: undefined, message: "The signer has already decided this suspension. The page has been reloaded." } };
            return result;
          }}
        />
      )}
      {row.requested_by_me && <p className="text-sm text-t2">{tx("You asked for this suspension. Another Owner must approve it to sign it sooner.")}</p>}
    </div>
  );
}

function ApproveNow({ clientId, requestId }: { clientId: string; requestId: string }) {
  const tx = useBoardText();
  const [approve, sending] = useApproveSuspensionMutation();
  const [open, setOpen] = useState(false);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function start() {
    setAsking(true);
    setError(null);
    const proven = await requestStepUp(APPROVE_PURPOSE);
    setAsking(false);
    if (proven) setOpen(true);
  }

  async function confirm() {
    setError(null);
    const result = await approve({ clientId, requestId });
    if (result.error) {
      setError(result.error);
      return;
    }
    setOpen(false);
    toast.success(tx("Approved. The signer signs the suspension now."));
  }

  return (
    <>
      <Button type="button" size="sm" disabled={asking} onClick={() => void start()}>{tx("Approve now")}</Button>
      <AlertDialog open={open} onOpenChange={(next) => { setError(null); setOpen(next); }}>
        <AlertDialogContent>
          <AlertDialogTitle>{tx("Approve this suspension now?")}</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div className="space-y-2">
              <p>{tx("The signer signs the suspension at once instead of at the end of its hold, then sends it to the client's servers.")}</p>
              <p>{tx("Every Owner is told that you approved it, and it is recorded in the audit log.")}</p>
            </div>
          </AlertDialogDescription>
          <div className="mt-3"><FormError message={error ? tx(errorText(error)) : null} /></div>
          <AlertDialogFooter>
            <AlertDialogCancel asChild><Button variant="ghost">{tx("Back")}</Button></AlertDialogCancel>
            <Button variant="destructive" disabled={sending.isLoading} onClick={() => void confirm()}>{tx("Approve and sign now")}</Button>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

function staleVersion(error: unknown): number | undefined {
  const apiError = error as Partial<ApiError> | undefined;
  return apiError?.code === "stale_version" && typeof apiError.version === "number" ? apiError.version : undefined;
}

function errorText(error: unknown): string {
  return suspendRefusalText((error as Partial<ApiError> | null)?.code) ?? describeApiError(error);
}

/** What a suspension does, in plain words (design/phase-3.md §4.1, §4.2). */
function WhatHappens({ action, name, state }: { action: "suspend" | "unsuspend"; name: string; state: Suspension }) {
  const tx = useFilledBoardText();
  const minutes = state.suspend_hold_minutes ?? SUSPEND_HOLD_MINUTES;
  const list = (lines: string[]) => <ul className="list-disc space-y-1 ps-5 text-sm">{lines.map((line) => <li key={line}>{line}</li>)}</ul>;
  if (action === "unsuspend") {
    return list([
      tx("The panel signs a new features file for {name} without suspended mode, so the client gets back exactly its features.", { name }),
      tx("The signer signs it at once: an un-suspension has no hold. Every Owner is told."),
      tx("Then it is sent to each server in service, again every hour until each one has installed it. Until then the client shows “Un-suspension pending”."),
      tx("Deployments to this client are allowed again once its status is active."),
    ]);
  }
  return (
    <>
      {list([
        tx("The panel signs a new features file for {name}: its current features plus suspended mode.", { name }),
        tx("The file waits in the signer's {minutes}-minute hold first. Every Owner is told. Any Owner may cancel it, and another Owner (not you) may approve it sooner.", { minutes }),
        tx("Then it is sent to each server in service, again every hour until each one has installed it. Until then the client shows “Suspension pending”."),
        tx("No deployment reaches this client while it is suspended."),
      ])}
      <div className="space-y-1 rounded-xl bg-soft p-3 text-sm">
        <p className="font-medium">{tx("On the client's platform")}</p>
        {list([
          tx("Students see a “service temporarily suspended” page and no content."),
          tx("Staff can still sign in, read only, with a banner: the platform is suspended. The client's staff will be told to contact Khatwa Support."),
          tx("No new payments. No data is deleted; backups and health checks go on."),
        ])}
        <p className="text-t3">
          {tx(state.support_link_set
            ? "This client's support WhatsApp group link is set. Sending it to the platform for that banner is the platform's part (open question Q12): not built yet."
            : "This client has no support WhatsApp group link set. Sending one to the platform for that banner is the platform's part (open question Q12): not built yet.")}
        </p>
        <p className="text-t3">
          {tx("The platform's suspended mode is not on the servers yet, and no server can install a features file yet, so for now the client will show “Suspension pending”.")}
        </p>
      </div>
    </>
  );
}

function SuspendForm({ client, action, onDone }: { client: Pick<ClientDetail, "id" | "name" | "status">; action: "suspend" | "unsuspend"; onDone: () => void }) {
  const tx = useFilledBoardText();
  const { currentData: state, error: loadError, refetch } = useGetSuspensionQuery(client.id);
  const [change, sending] = useChangeSuspensionMutation();
  const [reason, setReason] = useState("");
  // the version this person saw: a refusal for a newer one shows the error, and the next send is a new decision
  const [version, setVersion] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  const fields = fieldErrors(error);
  if (loadError) return <QueryError title={tx("Could not load the client's suspension")} error={loadError} retry={refetch} />;
  if (!state) return <Spinner />;
  const target = action === "suspend" ? "suspended" : "active";
  const blocked = state.waiting
    ? suspendRefusalText("suspension_waiting")
    : !state.has_set ? suspendRefusalText("no_features_set") : undefined;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending.isLoading || !reason.trim() || !state) return;
    setError(null);
    const result = await change({ clientId: client.id, action, version: version ?? state.version, reason });
    if (result.error) {
      setError(result.error);
      const latest = staleVersion(result.error);
      if (latest !== undefined) setVersion(latest);
      return;
    }
    const minutes = state.suspend_hold_minutes ?? SUSPEND_HOLD_MINUTES;
    toast.success(action === "suspend"
      ? tx("Suspension asked for: the signer holds it for {minutes} minutes, or until another Owner approves it.", { minutes })
      : tx("Un-suspension asked for: the signer signs it now."));
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4" noValidate>
      <WhatHappens action={action} name={client.name} state={state} />
      {state.status === target && (
        <p role="note" className="rounded-xl bg-blue-tint p-3 text-sm text-t1">
          {tx(action === "suspend"
            ? "The panel already shows this client as suspended. This suspension restores agreement with its servers: a new file is signed and delivered with the same checks, and the status stays suspended."
            : "The panel already shows this client as active. This un-suspension restores agreement with its servers: a new file is signed and delivered with the same checks, and the status stays active.")}
        </p>
      )}
      {blocked ? (
        <p role="alert" className="text-sm text-bad">{tx(blocked)}</p>
      ) : (
        <>
          <Field label={tx("Reason")} hint={tx("Why, in a sentence. Every Owner sees it in the notice and the alert.")}>
            <Textarea required aria-required="true" maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
          </Field>
          <FormError message={fields.reason?.map((line) => tx(line)).join(" ")} />
          <FormError message={error && !fields.reason ? tx(errorText(error)) : null} />
          <p className="text-sm text-t3">{tx("You will be asked for a fresh code from your authenticator app.")}</p>
        </>
      )}
      <DialogFooter>
        <Button type="submit" variant={action === "suspend" ? "destructive" : "default"} disabled={Boolean(blocked) || sending.isLoading || !reason.trim()}>
          {tx(action === "suspend" ? "Suspend client" : "Un-suspend client")}
        </Button>
      </DialogFooter>
    </form>
  );
}

/**
 * Suspend or Un-suspend (PR 3i; design/phase-3.md §4.1), for holders of clients.suspend: a dialog with what happens,
 * a written reason and a step-up (purpose clients.suspend, asked for by the base query). The main button changes the
 * status. While a suspension or un-suspension is pending, "Suspend again" or "Un-suspend again" is offered too: the
 * same action, which restores agreement with the servers (§4.1). Never while the signer still has the last one
 * waiting or in its hold (owner, 17 Dec 12:29): the server refuses that (`suspension_waiting`), and the hold's own
 * Approve now and Cancel are the actions then. The server checks everything again.
 */
export function SuspendActions({ client }: { client: Pick<ClientDetail, "id" | "name" | "status"> }) {
  const tx = useFilledBoardText();
  const [open, setOpen] = useState<"suspend" | "unsuspend" | null>(null);
  const { currentData: state } = useGetSuspensionQuery(client.id, { skip: client.status === "archived" });
  if (client.status === "archived") return null;
  const main = client.status === "suspended" ? "unsuspend" : "suspend";
  const again = client.status === "suspended" ? "suspend" : "unsuspend";
  const offerAgain = state?.client === client.id && PENDING.includes(state.state) && !state.waiting;
  const label = { suspend: "Suspend", unsuspend: "Un-suspend" } as const;
  return (
    <Dialog open={open !== null} onOpenChange={(next) => setOpen(next ? main : null)}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" variant={main === "suspend" ? "destructive" : "default"}>{tx(label[main])}</Button>
      </DialogTrigger>
      {offerAgain && (
        <Button type="button" size="sm" variant="outline" onClick={() => setOpen(again)}>
          {tx(again === "suspend" ? "Suspend again" : "Un-suspend again")}
        </Button>
      )}
      {open && (
        <DialogContent size="form" className="max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{tx(open === "suspend" ? "Suspend {name}?" : "Un-suspend {name}?", { name: client.name })}</DialogTitle>
          </DialogHeader>
          <DialogDescription className="sr-only">
            {tx(open === "suspend" ? "Suspending signs a features file with suspended mode." : "Un-suspending signs a features file without suspended mode.")}
          </DialogDescription>
          <SuspendForm client={client} action={open} onDone={() => setOpen(null)} />
        </DialogContent>
      )}
    </Dialog>
  );
}
