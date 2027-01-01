import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { isLost } from "./keyText";
import { LostNote } from "./LostNote";
import { type AccessKey, type KeyServer, type ServerAccess, listSince, useRemoveAccessKeyMutation, useRemoveEverywhereMutation } from "./serverAccessApi";
import { ARCHIVED_ONLY, ARCHIVED_WAY, CODE_AND_MAIL, NOT_READ, OFF_BUT_ON, OFF_UNSURE, SESSION_STAYS, namesIn, refusalText } from "./serverKeysText";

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

/** How this key stands in one read: its own row, or that of the same key listed anew. undefined: off the list and on no server. */
const rowIn = (list: ServerAccess, row: AccessKey) => {
  const all = [...list.keys, ...list.removed];
  return all.find((key) => key.id === row.id) ?? all.find((key) => key.fingerprint === row.fingerprint);
};
const isOff = (row: AccessKey | undefined) => !row || row.removed_at !== null;

/**
 * Removes a person's key from the list and from every server; only from the list when that is chosen by hand. The page
 * may be old, so nothing here rests on it: the window reads the list when it opens, and while that read fails it says
 * that it is not known where the key is. What came of it is told from the answer. The window lives in the page, not in
 * the row: the row goes when the person is off the list, and that alone is not what was asked for.
 */
export function RemoveWindow({ row, page, onLeaving, onClose }: {
  /** The person as the button stood by them: only who it is. */
  row: AccessKey;
  /** The page's newest read and when it came. */
  page: { data: ServerAccess | undefined; readAt: number | undefined };
  /** The removals on the servers have started: the page follows. `still`: where the key still is. */
  onLeaving: (still: KeyServer[] | null) => void;
  onClose: () => void;
}) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const dispatch = useAppDispatch();
  const [remove] = useRemoveAccessKeyMutation();
  const [removeEverywhere] = useRemoveEverywhereMutation();
  const [read, setRead] = useState<{ /** null: it failed. */ list: ServerAccess | null; at: number } | null>(null);
  const [onlyList, setOnlyList] = useState(false);
  const [more, setMore] = useState<KeyServer[]>([]);
  const [busy, setBusy] = useState(false);
  const under = useRef(false); // at once: several presses may come before `busy` is on the page
  const [refused, setRefused] = useState<unknown>(null);
  const [lost, setLost] = useState<{ everywhere: boolean; read: "reading" | "failed" | "done" } | null>(null);

  const readNow = async () => {
    const list = await dispatch(listSince(Date.now()));
    setRead({ list, at: Date.now() });
    return list;
  };
  const begun = useRef(false);
  useEffect(() => {
    if (begun.current) return;
    begun.current = true;
    void readNow();
  });

  const list = read && (page.data && (page.readAt ?? 0) > read.at ? page.data : read.list);
  const now = list ? rowIn(list, row) : row;
  const off = isOff(now);
  const servers = list && now ? now.servers : []; // without a read of its own it names none
  const live = servers.filter((server) => !server.archived), archived = servers.filter((server) => server.archived);
  const names = (some: KeyServer[]) => namesIn(some.map((server) => server.label), language);
  const notKnown = lost?.read === "reading" || lost?.read === "failed";
  const choice = Boolean(list) && !off && live.length > 0;
  // "only off the list" was chosen, and that cannot be sent any more: nothing else goes in its place without a new choice
  const mustChoose = onlyList && read !== null && !notKnown && (!list || (off && servers.length > 0));
  const everywhere = !onlyList;

  async function once(work: () => Promise<unknown>) {
    if (under.current) return;
    under.current = true;
    setBusy(true);
    try { await work(); } finally { under.current = false; setBusy(false); }
  }
  const sayOff = (still: KeyServer[]) => toast.success(still.length === 0 ? fill("{name} is off the list, and the key is on no server any more.", { name: row.name })
    : fill("{name} is off the list, and can still log in to: {servers}.", { name: row.name, servers: names(still) }));
  async function findOut(all: boolean) {
    setLost({ everywhere: all, read: "reading" });
    const list = await readNow();
    if (!list) return setLost({ everywhere: all, read: "failed" });
    const found = rowIn(list, row), still = found?.servers ?? [];
    if (isOff(found) && (!all || still.length === 0)) {
      sayOff(still);
      return onClose();
    }
    if (isOff(found)) onLeaving(null);
    setLost({ everywhere: all, read: "done" });
  }
  async function sendOnlyList() {
    const list = await readNow(); // the person decides by it: a server that came since is named before anything is sent
    const found = list ? rowIn(list, row) : undefined;
    if (!list || !found || isOff(found)) return;
    const came = found.servers.filter((server) => !servers.some((one) => one.id === server.id));
    if (came.length > 0) return setMore(came);
    const { data, error } = await remove(found.id);
    if (error) return isLost(error) ? findOut(false) : setRefused(error);
    sayOff(data.servers);
    onClose();
  }
  async function sendEverywhere() {
    const { data, error } = await removeEverywhere(now?.id ?? row.id);
    if (error) return isLost(error) ? findOut(true) : setRefused(error);
    const still = data.servers, started = still.filter((server) => !server.archived), beyond = still.filter((server) => server.archived);
    const unseen = list ? still.filter((server) => !servers.some((one) => one.id === server.id)) : [];
    toast.success(still.length === 0 ? fill("{name} is off the list, and the key is on no server any more.", { name: row.name }) : [
      started.length > 0 ? fill("{name} is off the list. Taking the key off has started on: {servers}.", { name: row.name, servers: names(started) }) : fill("{name} is off the list.", { name: row.name }),
      beyond.length > 0 && fill(ARCHIVED_ONLY, { servers: names(beyond) }),
      unseen.length > 0 && fill("These were not shown before you pressed: {servers}.", { servers: names(unseen) }),
    ].filter(Boolean).join(" "));
    onLeaving(still);
    onClose();
  }
  const send = () => once(async () => {
    setRefused(null);
    setLost(null);
    setMore([]);
    await (everywhere ? sendEverywhere() : sendOnlyList());
  });
  const choose = (only: boolean) => { setOnlyList(only); setMore([]); };

  const unsure = lost?.read === "done" && off && servers.length > 0;
  const said = unsure ? fill(OFF_UNSURE, { name: row.name, servers: names(servers) }) : undefined;
  const allTitle = fill(off ? "Take off all servers" : "Off the list and off all servers");
  const about = () => {
    if (!read) return null;
    if (!list) return <><p className="m-0">{fill(NOT_READ)}</p>{!mustChoose && <p className="m-0">{fill("The key comes off every server that has it.")}</p>}</>;
    if (off) {
      return servers.length === 0 ? <p className="m-0">{fill("{name} is off the list, and the key is on no server any more.", { name: row.name })}</p> : (
        <>
          {row.removed_at === null && !unsure && <p className="m-0 [overflow-wrap:anywhere]">{fill(OFF_BUT_ON, { name: row.name, servers: names(servers) })}</p>}
          {live.length > 0 && !mustChoose && <p className="m-0 [overflow-wrap:anywhere]">{fill("The key comes off: {servers}.", { servers: names(live) })}</p>}
        </>
      );
    }
    if (servers.length === 0) return <><p className="m-0">{fill("Servers prepared from now on will not have it. It is on no server.")}</p><p className="m-0">{fill("If it has come to one since, it comes off there too.")}</p></>;
    return <p className="m-0">{fill("Servers prepared from now on will not have it.")}</p>;
  };
  const opener = useRef(document.activeElement);
  return (
    <AlertDialog open onOpenChange={(next) => { if (!next) onClose(); }}>
      <AlertDialogContent onCloseAutoFocus={(event) => { event.preventDefault(); (opener.current as HTMLElement | null)?.focus(); }}>
        <AlertDialogTitle>{fill(off ? "Take the key of {name} off all servers?" : "Remove the key of {name}?", { name: row.name })}</AlertDialogTitle>
        <AlertDialogDescription asChild>
          <div className="space-y-2.5">
            {about()}
            {(choice || mustChoose) && (
              <div role="radiogroup" aria-label={fill("Where to remove it from")} className="grid gap-2">
                <Choice checked={everywhere} onChoose={() => choose(false)} title={allTitle}
                  text={!list ? fill("The key comes off every server that has it.") : off ? fill("The key comes off: {servers}.", { servers: names(live) }) : fill("For somebody who leaves. The key also comes off: {servers}.", { servers: names(live) })} />
                {choice && <Choice checked={onlyList} onChoose={() => choose(true)} title={fill("Only off the list")} text={fill("The key stays on these servers, and the person can still log in there: {servers}.", { servers: names(servers) })} />}
              </div>
            )}
            {read && everywhere && (!list || live.length > 0) && <p className="m-0 font-semibold text-t1">{fill(SESSION_STAYS)}</p>}
            {everywhere && archived.length > 0 && (
              <p className="m-0 [overflow-wrap:anywhere]"><span>{fill(ARCHIVED_ONLY, { servers: names(archived) })}</span>{" "}<span>{fill(ARCHIVED_WAY)}</span></p>
            )}
            <p className="m-0">{fill(CODE_AND_MAIL)}</p>
          </div>
        </AlertDialogDescription>
        {lost && (lost.read !== "done" || said || !off) ? (
          <LostNote read={lost.read === "done" ? "not_taken" : lost.read} said={said} busy={busy} stuck="The list could not be read again either. Until it is read, nothing more can be sent from here." lookAgain={() => void once(() => findOut(lost.everywhere))} />
        ) : <FormError message={more.length > 0 ? fill("Since you looked, the key has come to: {servers}. It would stay there too. Look again, then press once more.", { servers: names(more) }) : refused ? refusalText(refused, fill, language) : null} />}
        <AlertDialogFooter>
          <AlertDialogCancel asChild><Button variant="ghost">{fill("Cancel")}</Button></AlertDialogCancel>
          <Button variant="dangerConfirm" disabled={!read || busy || notKnown || mustChoose} onClick={() => void send()}>{fill(!read ? "Reading…" : off ? "Take off all servers" : "Remove the key")}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
