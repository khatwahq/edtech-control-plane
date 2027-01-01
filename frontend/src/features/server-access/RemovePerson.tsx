import { useRef, useState } from "react";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { isLost } from "./keyText";
import { LostNote } from "./LostNote";
import { type AccessKey, type KeyServer, listSince, useRemoveAccessKeyMutation, useRemoveEverywhereMutation } from "./serverAccessApi";
import { ARCHIVED_ONLY, ARCHIVED_WAY, CODE_AND_MAIL, type LostRead, SESSION_STAYS, namesIn, refusalText } from "./serverKeysText";

function Choice({ checked, onChoose, title, text }: { checked: boolean; onChoose: () => void; title: string; text: string }) {
  return (
    <label className={cn("flex cursor-pointer items-start gap-3 rounded-lg border px-3.5 py-2.5", checked ? "border-primary bg-brand-soft" : "border-line")}>
      <input type="radio" name="remove-from" checked={checked} onChange={onChoose} aria-label={title} className="mt-1 accent-primary" />
      <span className="grid min-w-0 gap-0.5">
        <span className="text-[13.5px] font-medium text-t1 ar:text-[14px]">{title}</span>
        <span className="text-[12px] leading-[1.6] text-t3 [overflow-wrap:anywhere] ar:text-[12.5px]">{text}</span>
      </span>
    </label>
  );
}

interface RemovePersonProps {
  row: AccessKey;
  /** The removals on the servers have started: the page follows. `still`: where the key still is. */
  onLeaving: (still: KeyServer[] | null) => void;
}

/**
 * Removes a person from the list; one who is on servers leaves these too, unless only the list is chosen. Somebody who is
 * off the list already leaves the servers. It sends one request for a press, and after a lost answer none before the
 * list was read again. An archived server is out of the panel's reach: the key stays there, and that is said.
 */
export function RemovePerson(props: RemovePersonProps) {
  return <RemoveWindow key={props.row.id} {...props} />; // an open window and what came back belong to one person
}

function RemoveWindow({ row, onLeaving }: RemovePersonProps) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const dispatch = useAppDispatch();
  const [remove] = useRemoveAccessKeyMutation();
  const [removeEverywhere] = useRemoveEverywhereMutation();
  const offList = row.removed_at !== null;
  const [open, setOpen] = useState(false);
  const [everywhere, setEverywhere] = useState(true);
  const [busy, setBusy] = useState(false);
  const under = useRef(false); // at once: several presses may come before `busy` is on the page
  const [refused, setRefused] = useState<unknown>(null);
  const [lost, setLost] = useState<LostRead | null>(null);
  const notKnown = lost === "reading" || lost === "failed";
  const fromServers = offList || (row.servers.length > 0 && everywhere);
  const names = (servers: KeyServer[]) => namesIn(servers.map((server) => server.label), language);
  const live = row.servers.filter((server) => !server.archived), archived = row.servers.filter((server) => server.archived);

  async function once(work: () => Promise<void>) {
    if (under.current) return;
    under.current = true;
    setBusy(true);
    try { await work(); } finally { under.current = false; setBusy(false); }
  }
  async function findOut() {
    setLost("reading");
    const now = await dispatch(listSince(Date.now()));
    if (!now) return setLost("failed");
    if (now.keys.some((key) => key.id === row.id)) return setLost("not_taken");
    if (offList && now.removed.some((key) => key.id === row.id)) return setLost("unsaid");
    // off the list, by this request or by somebody else's: what still stands on a server is on the page
    setLost(null);
    toast.success(fill("{name}'s key is off the list.", { name: row.name }));
    onLeaving(null);
    setOpen(false);
  }
  async function send() {
    setRefused(null);
    setLost(null);
    const { data, error } = fromServers ? await removeEverywhere(row.id) : { ...await remove(row.id), data: null };
    if (error) return isLost(error) ? findOut() : setRefused(error);
    const still = data?.servers ?? [], started = still.filter((server) => !server.archived), beyond = still.filter((server) => server.archived);
    toast.success(data && still.length === 0 ? fill("{name} is off the list, and the key is on no server any more.", { name: row.name }) : [
      started.length > 0 ? fill("{name} is off the list. Taking the key off has started on: {servers}.", { name: row.name, servers: names(started) })
        : fill(beyond.length > 0 ? "{name} is off the list." : "{name}'s key is off the list.", { name: row.name }),
      beyond.length > 0 && fill(ARCHIVED_ONLY, { servers: names(beyond) }),
    ].filter(Boolean).join(" "));
    if (data) onLeaving(still);
    setOpen(false);
  }
  return (
    <AlertDialog open={open} onOpenChange={(next) => { setOpen(next); if (next) { setEverywhere(true); setRefused(null); if (!notKnown) setLost(null); } }}>
      <AlertDialogTrigger asChild><Button variant="danger" size="sm" className={offList ? "flex-none" : undefined}>{fill(offList ? "Take off all servers" : "Remove · section")}</Button></AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>{fill(offList ? "Take the key of {name} off all servers?" : "Remove the key of {name}?", { name: row.name })}</AlertDialogTitle>
        <AlertDialogDescription asChild>
          <div className="space-y-2.5">
            {offList ? (
              <>
                <p className="m-0 [overflow-wrap:anywhere]">{fill("The key comes off: {servers}.", { servers: names(live) })}</p>
                <p className="m-0 font-semibold text-t1">{fill(SESSION_STAYS)}</p>
              </>
            ) : row.servers.length === 0 ? <p className="m-0">{fill("Servers prepared from now on will not have it. It is on no server.")}</p> : live.length === 0 ? <p className="m-0">{fill("Servers prepared from now on will not have it.")}</p> : (
              <>
                <p className="m-0">{fill("Servers prepared from now on will not have it.")}</p>
                <div role="radiogroup" aria-label={fill("Where to remove it from")} className="grid gap-2">
                  <Choice checked={everywhere} onChoose={() => setEverywhere(true)} title={fill("Off the list and off all servers")} text={fill("For somebody who leaves. The key also comes off: {servers}.", { servers: names(live) })} />
                  <Choice checked={!everywhere} onChoose={() => setEverywhere(false)} title={fill("Only off the list")} text={fill("The key stays on these servers, and the person can still log in there: {servers}.", { servers: names(row.servers) })} />
                </div>
                {everywhere && <p className="m-0 font-semibold text-t1">{fill(SESSION_STAYS)}</p>}
              </>
            )}
            {fromServers && archived.length > 0 && (
              <p className="m-0 [overflow-wrap:anywhere]"><span>{fill(ARCHIVED_ONLY, { servers: names(archived) })}</span>{" "}<span>{fill(ARCHIVED_WAY)}</span></p>
            )}
            <p className="m-0">{fill(CODE_AND_MAIL)}</p>
          </div>
        </AlertDialogDescription>
        {lost ? <LostNote read={lost} busy={busy} stuck="The list could not be read again either. Until it is read, nothing more can be sent from here." lookAgain={() => void once(findOut)} />
          : <FormError message={refused ? refusalText(refused, fill, language) : null} />}
        <AlertDialogFooter>
          <AlertDialogCancel asChild><Button variant="ghost">{fill("Cancel")}</Button></AlertDialogCancel>
          <Button variant="dangerConfirm" disabled={busy || notKnown} onClick={() => void once(send)}>{fill("Remove the key")}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
