import { type FormEvent, useEffect, useRef, useState } from "react";
import { Check, X } from "lucide-react";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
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
import { type FilledText, useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { hasPermission } from "@/features/auth/permissions";
import { serverReaders } from "@/components/layout/navigation";
import { cairoToday, formatExact, formatFeedTimeIn } from "@/lib/datetime";

import { isOwner } from "../hostRules";
import { type ClientDetail } from "../fleetApi";
import { type Language, useT } from "@/i18n";
import { describePurgeCode } from "@/features/deployments/codes";
import { useNextStep } from "./hubData";
import { RecordGoLive } from "./RecordGoLive";
import { type DemoPurge, type DemoPurgeServer, goLiveApi, type GoLiveServerCheck, type GoLiveState, useCheckGoLiveServersMutation, useGetGoLiveQuery, useGoLiveMutation } from "./goLiveApi";

/** What each check says, in words (the codes are the backend's `golive.checklist`). */
const CHECKS: Record<string, string> = {
  golive_client_not_active: "The client is active",
  client_busy: "No deployment is unfinished or unclear",
  golive_no_server: "The client has a server in service",
  golive_server_unproven: "Every server has a verified, signed deployment from UAT",
  golive_scripts_too_old: "Every server can be marked live (checked in the last 24 hours)",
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
  golive_scripts_too_old: "A server has not proven in the last 24 hours that it can be marked live. This request removed nothing. Check the servers, then try again.",
  server_busy: "Another deployment or job is running on a server of this client. Wait for it to end.",
  confirmation_mismatch: REFUSAL_TEXT.confirmation_mismatch!,
  reader_required: "You also need to be able to see clients and servers to take a client live.",
  owner_required: "Only an Owner may go live without an off-site backup.",
  permission_denied: "You do not hold the permission to take this client live.",
};

/** The part of the go-live query that the window reads; GoLiveButton owns the query, so it goes on when the window closes. */
interface GoLiveQuery { /** Read since the window was opened, and the last read worked. */ fresh: boolean;  currentData?: GoLiveState; error?: unknown; isError: boolean; refetch: () => unknown; /** Read it again: until that read is back, nothing is `fresh`. */ readAgain: () => void }

/** The refusals about a server's own state and its SSH channel (backend prechecks.check_channel). */
const SERVER_CODES = new Set(["server_archived", "server_state", "host_key_not_pinned", "host_hold", "no_ssh_key"]);

/** Where one server is, in words. `ready`: it can be marked live and nothing is removed yet. `purged`: no demo data is on it (removed, or there was none) and it waits for the others before it is marked live. */
const SERVER_STATE: Record<string, string> = { queued: "Waiting for its turn", ready: "Checked, waiting for the other servers", purged: "No demo data left, waiting for the other servers", done: "Done", failed: "Failed" };

/** What became of one server's demo data in this attempt. Not known counts as `maybe`: only a server's own word makes `none`. */
function dataOn(row: DemoPurgeServer): "removed" | "maybe" | "none" {
  if (row.applied !== undefined) return row.applied ? "removed" : row.may_have_removed === false ? "none" : "maybe";
  // an older panel does not send `applied`: from what else it says
  if (Object.values(row.deleted ?? {}).some((count) => count > 0) || (row.backup_id && !row.failure_code)) return "removed";
  return row.may_have_removed !== false || row.backup_id ? "maybe" : "none";
}

/** A server's name at the start of its wrapping line, never blank. What follows moves down first; only a name wider than the line itself breaks. */
function ServerName({ label }: { label: string }) {
  const tx = useBoardText();
  return <bdi dir={label ? "ltr" : undefined} className="min-w-0 max-w-full font-mono text-[12.5px] text-t1 [overflow-wrap:anywhere]">{label || tx("a server without a name")}</bdi>;
}

/** Server names inside a sentence: each in one piece (no break at its hyphens) and, in Arabic, read from the right. */
function names(rows: { label: string }[], fill: FilledText, language: Language): string {
  const list = rows.map((row) => `\u2068${(row.label || fill("a server without a name")).replaceAll("-", "\u2060-\u2060")}\u2069`);
  return language === "ar" ? `\u200f${list.join("، ")}` : list.join(", ");
}

/** The code of a server on which nothing ran, because the attempt ended on another one (backend purge.NOT_RUN). */
const NOT_RUN = "aborted";

const total = (counts: Record<string, number> | undefined) => Object.values(counts ?? {}).reduce((sum, count) => sum + count, 0);

/** Where one server stands while the go-live runs. */
function serverState(row: DemoPurgeServer, fill: FilledText): string {
  if (row.marked_live === "yes") return fill("Marked live");
  if (row.state === "ready" && total(row.planned) > 0) return fill("Checked. Demo rows to remove: {n}", { n: total(row.planned) });
  return fill(SERVER_STATE[row.state] ?? "Working");
}

/** A go-live that stopped half way: some of its servers are live and the client is not. */
const isHalfDone = (purge: DemoPurge | null) => purge?.state === "failed" && purge.servers.some((row) => row.marked_live === "yes" || row.marked_live === "maybe");

/** How far a failed go-live came. The servers' own words only: without `marked_live` nothing is said of live servers. */
function stoppedSentence(purge: DemoPurge, fill: FilledText, language: Language): string {
  const live = purge.servers.filter((row) => row.marked_live === "yes").length;
  const unsure = purge.servers.filter((row) => row.marked_live === "maybe");
  return [
    live === 0 ? fill(unsure.length ? "The last go-live stopped. The client is still in UAT. Press “Continue” to check the servers again and finish." : "The last go-live stopped. The client is still in UAT, and you can try again.")
      // of this attempt: the client may have got another server since
      : live === purge.servers.length ? fill("The servers of the last go-live are live, but the client is still in UAT. Press “Continue” to check all of the client's servers and finish.")
      : fill("Servers live: {live} of {all}. The client stays in UAT until the rest are live too. Press “Continue” to finish: a live server is not changed again.", { live, all: purge.servers.length }),
    unsure.length > 0 && fill("Not sure yet whether these are live: {servers}.", { servers: names(unsure, fill, language) }),
  ].filter(Boolean).join(" ");
}

/**
 * What a failed go-live says of the demo data: first what this attempt did, from every one of its servers, then what the
 * server knows of all attempts (`overall`: a second try finds nothing left to delete). It says that nothing was removed
 * only when each server of the attempt says so, and never from an answer that is not `fresh`.
 */
function dataSentence(purge: DemoPurge, overall: string | undefined, fresh: boolean, fill: FilledText, language: Language): string {
  const on = (what: string) => names(purge.servers.filter((row) => dataOn(row) === what), fill, language);
  const removed = purge.servers.some((row) => dataOn(row) === "removed") && on("removed");
  const maybe = purge.servers.some((row) => dataOn(row) === "maybe") && on("maybe");
  if (removed) return [fill("This attempt removed demo data from: {servers}.", { servers: removed }), maybe && fill("It may also have removed demo data from: {servers}.", { servers: maybe })].filter(Boolean).join(" ");
  const unsure = "Demo data may already be gone from a server: the panel cannot be sure.";
  if (!fresh) return fill(unsure);
  if (overall === "no" && !purge.servers.some((row) => row.may_have_removed)) return fill("No demo data was removed.");
  const before = "Demo data was already removed from at least one server.";
  if (purge.servers.length === 0) return fill(overall === "yes" ? before : unsure);
  if (maybe) return [fill("This attempt may have removed demo data from: {servers}. The panel cannot be sure.", { servers: maybe }), overall === "yes" && fill(before)].filter(Boolean).join(" ");
  return fill(overall === "yes" ? "This attempt removed no demo data, but an earlier one already removed it from at least one server."
    : "This attempt removed no demo data, but an earlier one may have: the panel cannot be sure.");
}

/** Why the last go-live stopped: one headline over all its servers, then each server by name with its own reason. */
function PurgeFailure({ purge, overall, fresh }: { purge: DemoPurge; overall?: string; fresh: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  // a reason of the whole attempt; one that a server gave stands beside that server's name
  const own = purge.failure_code && !purge.servers.some((row) => row.failure_code === purge.failure_code);
  return (
    <div role="alert" className="flex flex-col gap-2 rounded-lg bg-bad-tint p-3 text-[13px] leading-[1.6] text-bad">
      <p className="m-0 [overflow-wrap:anywhere]">
        {stoppedSentence(purge, fill, language)}
        {own ? <> {describePurgeCode(purge.failure_code, language)}</> : null}
        {" "}{dataSentence(purge, overall, fresh, fill, language)}
      </p>
      {purge.servers.length > 0 && (
        <ul aria-label={fill("What happened on each server")} className="m-0 flex list-none flex-col gap-1.5 p-0">
          {purge.servers.map((row) => (
            <li key={row.server} className="flex flex-wrap items-baseline gap-x-2.5">
              <ServerName label={row.label} />
              {row.marked_live === "yes" && <span className="text-t2">{fill("Marked live")}</span>}
              {row.marked_live === "yes" && (!row.failure_code || row.failure_code === NOT_RUN) ? null : (
                <span className={row.failure_code ? "" : "text-t2"}>
                  {row.failure_code ? describePurgeCode(row.failure_code, language) : fill(dataOn(row) === "removed" ? "Demo data removed" : row.state === "done" ? "No demo data on it" : SERVER_STATE[row.state] ?? "Working")}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const isRunning = (purge: DemoPurge | null | undefined) => purge?.state === "queued" || purge?.state === "running";

const isChecking = (rows: GoLiveServerCheck[] | undefined) => Boolean(rows?.some((row) => row.state === "queued" || row.state === "running"));
const CHECK_STATE: Record<string, string> = { none: "Not checked yet", queued: "Waiting for its turn", running: "Checking now", ok: "Ready" };

/** Each server's own answer to "can you be marked live?", and the button that asks. It reads only: nothing changes on a server. */
function ServerChecks({ clientId, rows, tx }: { clientId: string; rows: GoLiveServerCheck[]; tx: (en: string) => string }) {
  const { language } = useT();
  const [ask, asking] = useCheckGoLiveServersMutation();
  const failure = (code: string) => (code === "timeout" || code === "lost" ? tx("The server did not answer. The check itself changes nothing on it.") : describePurgeCode(code, language));
  return (
    <section aria-label={tx("The servers' own check")} className="flex flex-col gap-2 rounded-lg border border-line p-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="m-0 text-[13px] font-medium text-t1">{tx("The servers' own check")}</h3>
        <Button type="button" variant="secondary" size="compact" loading={asking.isLoading || isChecking(rows)} disabled={rows.length === 0} onClick={() => { void ask(clientId); }}>{tx("Check the servers")}</Button>
      </div>
      {rows.map((row) => (
        <div key={row.server} className="flex flex-wrap items-baseline gap-x-2.5 text-[13px] leading-[1.6]">
          <ServerName label={row.label} />
          <span className={row.state === "failed" ? "text-bad" : "text-t3"}>{row.state === "failed" ? failure(row.failure_code) : tx(row.state === "ok" && row.stage === "live" ? "Marked live" : CHECK_STATE[row.state] ?? "Not checked yet")}</span>
          {row.checked_at && <time dateTime={row.checked_at} title={formatExact(row.checked_at)} className="ms-auto text-[12px] text-t3">{formatFeedTimeIn(row.checked_at, new Date(), language)}</time>}
        </div>
      ))}
      {asking.error ? <p role="alert" className="m-0 text-[13px] text-bad">{refusalText(asking.error, tx, language)}</p> : null}
    </section>
  );
}

/**
 * Beside the go-live form: servers that already say they are live while the client is in UAT, and how a go-live done by
 * hand gets recorded. An older panel does not send `can_record_by_hand`: then nothing is said.
 */
function DoneByHand({ state, owner, onRecord }: { state: GoLiveState; owner: boolean; onRecord: () => void }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  if (state.can_record_by_hand === undefined) return null;
  // a go-live of the panel's own that stopped half way: “Continue” finishes it, unless an Owner finished it by hand
  if (isHalfDone(state.demo_purge ?? null)) return owner && state.can_record_by_hand ? <Button type="button" variant="secondary" size="compact" className="self-start" onClick={onRecord}>{fill("It was done by hand: record it")}</Button> : null;
  const rows = state.server_checks ?? [];
  const live = rows.filter((row) => row.stage === "live");
  if (live.length > 0) {
    return (
      <p className="m-0 rounded-lg bg-warn-tint p-3 text-[13px] leading-[1.6] text-warn-text [overflow-wrap:anywhere]">
        {fill("These servers say they are live, but the client is still in UAT: {servers}.", { servers: names(live, fill, language) })}
        {" "}{fill(owner ? "If the go-live was done by hand, you can record it here once every server says it is live." : "If the go-live was done by hand, an Owner can record it here.")}
      </p>
    );
  }
  return owner && rows.some((row) => !row.stage)
    ? <p className="m-0 text-[13px] leading-[1.6] text-t3">{fill("Was the go-live already done by hand? Press “Check the servers” first: the panel does not know now whether they are live.")}</p> : null;
}

/** While the servers remove their demo data (go live has started, the client is not live yet). */
function PurgeProgress({ purge, stale, tx, onClose }: { purge: DemoPurge; stale: boolean; tx: (en: string) => string; onClose: () => void }) {
  const { language } = useT();
  const fill = useFilledBoardText();
  return (
    <div className="flex min-w-0 flex-col gap-4" role="status">
      <div className="flex items-center gap-2.5 text-[13.5px] text-t1"><Spinner />{tx("Getting the client's servers ready to go live…")}</div>
      <p className="m-0 text-[13px] leading-[1.6] text-t3">{tx("The client goes live when every server has finished. You can close this window; nothing is lost.")}</p>
      <ul className="m-0 flex list-none flex-col rounded-lg bg-soft p-0 px-3.5">
        {purge.servers.map((row, index) => (
          <li key={row.server} className={`flex min-h-[38px] flex-wrap items-center gap-x-2.5 py-1.5 text-[13px] ${index ? "border-t border-line" : ""}`}>
            <ServerName label={row.label} />
            <span className="ms-auto text-t3">{row.failure_code ? describePurgeCode(row.failure_code, language) : serverState(row, fill)}</span>
          </li>
        ))}
      </ul>
      {stale && <p className="m-0 text-[13px] leading-[1.6] text-warn-text">{tx("The latest state could not be loaded. The panel keeps trying; the work on the servers goes on.")}</p>}
      <DialogFooter><Button type="button" variant="ghost" onClick={onClose}>{tx("Close")}</Button></DialogFooter>
    </div>
  );
}

function refusalText(error: unknown, tx: (en: string) => string, language: Language): string {
  const code = (error as { code?: string } | null)?.code;
  if (code && Object.hasOwn(GO_LIVE_TEXT, code)) return tx(GO_LIVE_TEXT[code]!);
  // a server that cannot be reached now (its key, its hold): the purge's own sentences
  if (code && SERVER_CODES.has(code)) return describePurgeCode(code, language);
  return describeApiError(error);
}

/**
 * Take a client from UAT to Live, once (backend deployments.golive). The person types the client's slug, records the UAT
 * sign-off (date and note) and sees the checks as the server runs them. A failed off-site backup check can be waived by
 * an Owner alone, with a written reason; the badge on the hub then stays. The server decides every one of these again,
 * and asks for a fresh authenticator code (step-up clients.go_live) when the request is sent.
 */
function GoLiveDialog({ client, state, onClose }: { client: ClientDetail; state: GoLiveQuery; onClose: () => void }) {
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const owner = isOwner(me);
  const [goLive, saving] = useGoLiveMutation();
  const [confirm, setConfirm] = useState("");
  const [day, setDay] = useState("");
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const [waive, setWaive] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const sending = useRef(false); // a second Enter before the button turns off

  const checks = state.currentData?.checklist ?? [];
  const failing = checks.filter((check) => !check.ok);
  const waivable = failing.filter((check) => check.owner_may_override); // the checks an Owner may waive, as the server says
  const backupFails = waivable.length > 0;
  // Without the servers' own check in the list, the demo data could be removed for nothing: off, never a guess.
  const proven = checks.some((check) => check.code === "golive_scripts_too_old");
  const blocked = !proven || failing.some((check) => !check.owner_may_override);
  const needsWaiver = backupFails && !blocked;
  const inFuture = day > cairoToday(); // the server refuses it too
  // never on checks from before this opening, nor after a read that failed
  const ready = state.fresh && confirm === client.slug && Boolean(day) && !inFuture && note.trim().length > 0
    && !blocked && (!needsWaiver || (owner && waive && reason.trim().length > 0));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || sending.current) return;
    sending.current = true;
    setError(null);
    const result = await goLive({
      clientId: client.id, confirm, signed_off_on: day, signoff_note: note.trim(),
      ...(needsWaiver ? { override_reason: reason.trim() } : {}),
    });
    sending.current = false;
    if (result.error) { setError(result.error); return; }
    // the server answers 202: go live has only STARTED (the servers remove the demo data first). Live only when the record exists (GoLiveButton watches for it).
    if (!result.data?.record) toast.success(tx("Go live started"));
  }

  const latest = state.currentData?.demo_purge ?? null;
  const running = isRunning(latest);
  // in place of Go live, and for as long as the window is open: a later read must not take away what was typed
  const [byHand, setByHand] = useState(false);
  if (!byHand && state.fresh && owner && state.currentData?.can_record_by_hand && !isHalfDone(latest)) setByHand(true);

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="w-[560px] max-w-full rounded-[14px] border border-line-panel bg-raised p-6">
        <DialogHeader>
          <DialogTitle className="text-[16px] font-semibold text-t1">{tx(byHand ? "Record a go-live done by hand" : "Go live")} · {client.name}</DialogTitle>
          <DialogDescription className="text-[13px] leading-[1.6] text-t3">
            {tx(byHand ? "This only writes down what already happened. Nothing runs on the server." : "This moves the client from UAT to Live. It happens once and is recorded in the audit log.")}
          </DialogDescription>
        </DialogHeader>
        {state.error && !state.currentData ? <QueryError title={tx("The checks could not be loaded")} error={state.error} retry={() => state.refetch()} /> : !state.currentData ? <Spinner /> : (
          byHand ? (
            <RecordGoLive client={client} state={state} typed={{ confirm, signed_off_on: day, signoff_note: note }} onClose={onClose}>
              <ServerChecks clientId={client.id} rows={state.currentData.server_checks ?? []} tx={tx} />
            </RecordGoLive>
          ) :
          running ? <PurgeProgress purge={latest!} stale={state.isError} tx={tx} onClose={onClose} /> :
          <form onSubmit={submit} className="flex min-w-0 flex-col gap-4">
            {latest?.state === "failed" && <PurgeFailure purge={latest} overall={state.currentData.demo_data_removed} fresh={state.fresh} />}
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
            {state.currentData.server_checks ? <ServerChecks clientId={client.id} rows={state.currentData.server_checks} tx={tx} />
              : <p className="m-0 rounded-lg bg-warn-tint p-3 text-[13px] leading-[1.6] text-warn-text">{tx("The panel cannot ask the servers yet whether they can be marked live, so go live is off.")}</p>}
            <DoneByHand state={state.currentData} owner={owner} onRecord={() => setByHand(true)} />
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-[180px_minmax(0,1fr)]">
              <FormField label={tx("UAT sign-off date")} required error={inFuture ? tx("The sign-off date cannot be in the future.") : undefined}><DatePicker placeholder={tx("Pick a date")} value={day} onChange={setDay} aria-label={tx("UAT sign-off date")} /></FormField>
              <FormField label={tx("Sign-off note")} required help={tx("Who signed off and how.")}>
                <TextControl maxLength={500} value={note} onChange={(event) => setNote(event.target.value)} />
              </FormField>
            </div>
            {needsWaiver && (
              <div role="group" aria-label={tx("Off-site backup waiver")} className="flex flex-col gap-3 rounded-lg border border-warn-tint bg-warn-tint p-3.5">
                <p className="m-0 text-[13px] leading-[1.6] text-warn-text">
                  {owner
                    ? tx("There is no recent off-site backup. As an Owner you may go live anyway, with a written reason. The client keeps a mark that it went live without one.")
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
            {Boolean(error) && <p role="alert" className="m-0 text-[13px] text-bad">{refusalText(error, tx, language)}</p>}
            {state.isError ? <QueryError compact title={tx("The checks could not be loaded")} error={state.error} retry={() => state.refetch()} />
              : !state.fresh && <p role="status" className="m-0 text-[13px] text-t3">{tx("Reading the checks again…")}</p>}
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={onClose}>{tx("Cancel")}</Button>
              <Button type="submit" disabled={!ready} loading={saving.isLoading}>{tx(isHalfDone(latest) ? "Continue · control" : "Go live")}</Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

/**
 * The header's Go live button, for a client in UAT and a person who may take it live (the server asks again, and for a
 * fresh code). `hidden` leaves the button out and keeps the watch on a running go-live. It is the page's main button only when no onboarding step is left: the next step is that button before.
 */
export function GoLiveButton({ client, hidden = false }: { client: ClientDetail; hidden?: boolean }) {
  const tx = useBoardText();
  const me = useMe();
  const { next } = useNextStep(client.id);
  const [open, setOpen] = useState(false);
  const [openedAt, setOpenedAt] = useState(0);
  const [watching, setWatching] = useState(false); // from the first opening on: closing the window does not stop it
  const [poll, setPoll] = useState(0);
  const state = useGetGoLiveQuery(client.id, { skip: !watching, pollingInterval: poll, refetchOnMountOrArgChange: true });
  const dispatch = useAppDispatch();
  /** Each opening reads the checks again: what failed or passed the last time may have changed since. */
  const readAgain = () => {
    if (watching) void state.refetch();
    setOpenedAt(Date.now());
  };
  const openIt = () => {
    readAgain();
    setWatching(true);
    setOpen(true);
  };
  const running = isRunning(state.currentData?.demo_purge);
  const live = Boolean(state.currentData?.record);
  const checking = isChecking(state.currentData?.server_checks);
  useEffect(() => { setPoll(running || checking ? 3000 : 0); }, [running, checking]);
  useEffect(() => {
    if (!live) return;
    // the servers finished while this page was open: the header and every list still say UAT
    toast.success(tx(state.currentData?.record?.by_hand ? "Go-live recorded" : "Client is live"));
    setOpen(false);
    dispatch(goLiveApi.util.invalidateTags(["Clients"]));
  }, [live]); // eslint-disable-line react-hooks/exhaustive-deps
  const allowed = hasPermission(me, "clients.go_live") && serverReaders.some((key) => hasPermission(me, key));
  if (!allowed || client.stage !== "uat" || client.status !== "active") return null;
  return (
    <>
      {!hidden && <Button variant={next ? "secondary" : "default"} onClick={openIt}>{tx("Go live")}</Button>}
      {open && <GoLiveDialog client={client} state={{ ...state, fresh: !state.isError && (state.fulfilledTimeStamp ?? 0) >= openedAt, readAgain }} onClose={() => setOpen(false)} />}
    </>
  );
}
