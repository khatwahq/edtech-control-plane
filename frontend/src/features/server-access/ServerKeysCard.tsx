import { Loader2, Plus } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { Mono } from "@/features/finance/expenses/bits";
import { LoadingLine } from "@/features/finance/expenses/states";
import { Code, Part, PartNote } from "@/features/fleet/sheetParts";
import { useT } from "@/i18n";
import { formatDayIn, formatExactIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { isLost } from "./keyText";
import { LostNote } from "./LostNote";
import { AddServerKey, RemoveServerKey, type Target } from "./ServerKeyWindows";
import { type LastChange, type OtherKey, type ServerKeys, type ServerPerson, keysSince, useGetServerKeysQuery, useRefreshServerKeysMutation } from "./serverKeysApi";
import { GIVES_SHELL, READ_LOST, REPLACED, SESSION_STAYS, STILL_OPENS, isReading, isWorking, paceOf, reasonText, refusalText, whyNotAdd, whyNotRemove } from "./serverKeysText";
import { useKeyChange } from "./useKeyChange";

const SMALL = "text-[12px] leading-[1.6] text-t3";
const BADGE = "h-auto min-h-5 whitespace-normal";

const STATE: Record<ServerPerson["state"], [BadgeTone, string]> = {
  on: ["ok", "On this server"], off: ["neutral", "Not on this server"], waiting: ["warn", "Waits for a second Owner"], adding: ["blue", "Being added"], removing: ["blue", "Being removed"],
  unclear: ["warn", "Not known yet"], unknown: ["neutral", "Not read yet"],
};

const UNSURE: [BadgeTone, string] = ["warn", "Not known if it is there"];

/** One key: whose, how it stands, its fingerprint and kind, and its button. */
function KeyRow({ name, badges, fingerprint, type, meta, action }: { name: string; badges: ReactNode; fingerprint: string | null; type: string | null; meta: string | null; action: ReactNode }) {
  const fill = useFilledBoardText();
  return (
    <li className="flex items-start gap-3 border-t border-line py-2.5 first:border-t-0 first:pt-0">
      <div className="flex min-w-0 flex-1 flex-col items-start gap-1 ar:[&>code]:text-end">
        <span className="flex max-w-full flex-wrap items-center gap-x-2 gap-y-1"><span dir="auto" className="max-w-full truncate text-[13.5px] font-semibold text-t1">{name}</span>{badges}</span>
        {fingerprint ? <Code>{fingerprint}</Code> : <span className={SMALL}>{fill("Fingerprint not known")}</span>}
        {(type || meta) && <span className={`flex flex-wrap gap-x-3 ${SMALL}`}>{type && <Mono>{type}</Mono>}{meta && <span>{meta}</span>}</span>}
      </div>
      {action}
    </li>
  );
}

function PersonRow({ person, read, remove }: { person: ServerPerson; /** The server was read at some time. */ read: boolean; remove: ReactNode }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const unsure = person.state === "unknown" && read; // sent there after that read, or a removal without a sure end
  const [tone, text] = unsure ? UNSURE : STATE[person.state];
  const stands = ["on", "waiting", "adding", "unclear", "unknown"].includes(person.state); // a later removal takes the place of what came before it
  const byHand = person.state === "on" && !person.can_remove;
  const stillThere = !person.on_list && person.state === "on";
  return (
    <KeyRow name={person.name} fingerprint={person.fingerprint} type={person.type}
      meta={[person.added_on && fill("Added {day}", { day: formatDayIn(person.added_on, language) }), byHand && fill("Put there by hand: a technical person takes it off, on the server"), unsure && fill("Read the server again to find out.")].filter(Boolean).join(" · ")}
      badges={stillThere ? <StatusBadge tone="warn" dot className={BADGE}>{fill("Off the list, still on this server")}</StatusBadge>
        : <><StatusBadge tone={tone} dot className={BADGE}>{fill(text)}</StatusBadge>{!person.on_list && <StatusBadge tone="warn" className={BADGE}>{fill("Off the list")}</StatusBadge>}</>}
      action={stands && person.can_remove && remove} />
  );
}

function OtherRow({ row, remove }: { row: OtherKey; remove: ReactNode }) {
  const fill = useFilledBoardText();
  return (
    <KeyRow name={row.label || fill("Key without a name")} fingerprint={row.fingerprint} type={row.type}
      meta={fill(row.can_remove ? "Put there from the panel, which has lost its own record of it" : "Not put there from the panel")}
      badges={null} action={row.can_remove && row.fingerprint && remove} />
  );
}

/** What is at work now, and how the last change ended. An unclear one is never called done or failed. */
function Latest({ data }: { data: ServerKeys }) {
  const fill = useFilledBoardText();
  const change = data.last_change;
  const name = change ? change.name ?? change.fingerprint : "";
  const running = change?.state === "queued" || change?.state === "running";
  const working = !isWorking(data) ? null
    : running ? fill(change.action === "add" ? "The key of {name} is being added…" : "The key of {name} is being taken off…", { name })
      : fill(isReading(data) ? "Reading the server" : "A change is at work on this server");
  return (
    <>
      {working && <Working>{working}</Working>}
      {change && !running && <Ended change={change} name={name} />}
    </>
  );
}

const Working = ({ children }: { children: string }) => (
  <p role="status" className="m-0 flex items-start gap-2 text-[13px] leading-[1.6] text-t2">
    <Loader2 aria-hidden="true" className="mt-0.5 size-4 flex-none animate-spin motion-reduce:animate-none" /><span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
  </p>
);

/** How the last change ended: the note's tone, its title and what follows. */
function endOf(change: LastChange): readonly ["ok" | "bad" | "warn" | "info", string, string | null] {
  const add = change.action === "add";
  if (change.state === "done") return ["ok", add ? "The key of {name} was put on this server." : "The key of {name} was taken off this server.", add ? null : SESSION_STAYS];
  if (change.state === "waiting") return ["info", "The key of {name} waits for a second Owner.", null];
  if (change.state === "failed" && change.reason === "replaced") return ["info", add ? "Adding the key of {name} was replaced." : "Taking off the key of {name} was replaced.", REPLACED];
  if (change.state === "failed") return ["bad", add ? "The key of {name} was not added." : "The key of {name} was not taken off.", reasonText(change.reason)];
  return ["warn", add ? "It is not known yet whether the key of {name} was added." : "It is not known yet whether the key of {name} was taken off.",
    "The server's answer was lost. The panel reads the server again by itself, and that read decides. Until then this key cannot be added again. You can still take it off."];
}

function Ended({ change, name }: { change: LastChange; name: string }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const [tone, title, text] = endOf(change);
  return (
    <div className="[overflow-wrap:anywhere]">
      <PartNote tone={tone} title={fill(title, { name })}>
        {text && <p className="m-0">{fill(text)}</p>}
        {change.action === "remove" && change.state === "failed" && change.reason === "not_managed" && <p className="m-0 font-semibold">{fill(STILL_OPENS)}</p>}
        <p className={`m-0 ${SMALL}`}>{fill("Asked for by {person}, {time}", { person: change.by, time: formatExactIn(change.at, language) })}</p>
      </PartNote>
    </div>
  );
}

/** Why the list below is not what stands on the server now. */
function StateNote({ data }: { data: ServerKeys }) {
  const fill = useFilledBoardText();
  if (data.state === "never_read") return <PartNote tone="info"><p className="m-0">{fill("Nobody has read this server yet, so it is not known who can log in. Press “Read again” first.")}</p></PartNote>;
  if (data.state === "not_offered") {
    return <PartNote tone="warn" title={fill("Not available on this server yet")}><p className="m-0">{fill("The scripts on this server are too old for this. They have to be refreshed first. Until then a technical person adds keys and takes them off by hand, on the server.")}</p></PartNote>;
  }
  if (data.state === "unreachable") {
    return <PartNote tone="warn" title={fill("The server could not be read.")}><p className="m-0">{fill(data.read_at ? "This is how it stood at the last read. It may have changed since." : "So it is not known who can log in.")}</p></PartNote>;
  }
  return null;
}

/**
 * Who can log in to one running server over SSH: the people of the list with how their key stands there, and the keys
 * that are nobody's of the list. Adding and taking off is a job on the server; the card follows it. Only for somebody
 * with servers.access.manage (the caller checks). A panel whose API does not have it yet (404) shows no card.
 */
export function ServerKeysCard({ server }: { server: { id: string; label: string } }) {
  return <KeysOf key={server.id} server={server} />; // an open window, a typed key and what came back belong to one server
}

function KeysOf({ server }: { server: { id: string; label: string } }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const [poll, setPoll] = useState(0);
  const query = useGetServerKeysQuery(server.id, { pollingInterval: poll, skipPollingIfUnfocused: true, refetchOnMountOrArgChange: true, refetchOnFocus: true });
  const [refresh, refreshing] = useRefreshServerKeysMutation();
  const [readRefused, setReadRefused] = useState<unknown>(null);
  const asking = useRef(false);
  const [open, setOpen] = useState<"add" | Target | null>(null);
  const dispatch = useAppDispatch();
  const [look, setLook] = useState<"reading" | "failed" | "ready">("ready"); // the open window's own read: the card may be old
  const turn = useRef(0);
  const data = query.currentData;
  const change = useKeyChange(server.id, { data, readAt: query.fulfilledTimeStamp });
  if (change.arrived) { // once, while drawing: a still later read must not bring the window back
    change.clear();
    setOpen(null);
  }
  const pace = data ? paceOf(data) : 0;
  useEffect(() => setPoll(pace), [pace]);

  const part = (children: ReactNode) => <Part id="ssh-keys" title={fill("Who can log in (SSH)")} hint={fill(GIVES_SHELL)}>{children}</Part>;
  if (!data) {
    const error = query.error as { status?: number } | undefined;
    if (error?.status === 404) return null;
    // the panel's own words for a code it knows, a general sentence for the others
    return part(error ? <QueryError compact title={fill("Could not load who can log in")} error={error.status === 0 ? error : { message: refusalText(error, fill, language) }} retry={query.refetch} /> : <LoadingLine>{fill("Loading")}</LoadingLine>);
  }

  async function readAgain() {
    if (asking.current) return; // several presses may come before the button is off
    asking.current = true;
    const result = await refresh({ serverId: server.id });
    asking.current = false;
    setReadRefused(result.error ?? null);
  }
  async function lookNow() {
    const mine = ++turn.current;
    setLook("reading");
    const now = await dispatch(keysSince(server.id, Date.now()));
    if (mine === turn.current) setLook(now ? "ready" : "failed");
  }
  const show = (next: "add" | Target) => { change.clear(); setOpen(next); void lookNow(); };
  const close = () => setOpen(null);
  const sending = change.busy || change.notKnown;
  const problem = change.lost
    ? <LostNote read={change.lost} seen={change.seen} busy={change.busy} stuck="The card could not be read again either. Until it is read, nothing more can be sent from here." lookAgain={() => void change.lookAgain().then((taken) => { if (taken) close(); })} />
    : change.refused ? <FormError message={refusalText(change.refused, fill, language, change.adding)} /> : null;
  const removeButton = (target: Target) => whyNotRemove(data) === null && (
    <Button type="button" variant="danger" size="compact" className="flex-none" disabled={sending} aria-label={target.name ? fill("Take the key of {name} off", { name: target.name }) : fill("Take the key {fingerprint} off", { fingerprint: target.fingerprint })}
      onClick={() => show(target)}>{fill("Remove · section")}</Button>
  );
  const window = { label: server.label, data, change, problem, close, look, lookNow: () => void lookNow() };
  return part(
    <>
      <div className="flex flex-wrap items-center gap-2">
        {data.read_at && <span className={`me-auto ${SMALL}`}>{fill("Read: {when}", { when: formatExactIn(data.read_at, language) })}</span>}
        <span className="flex flex-wrap gap-2">
          <Button type="button" size="sm" variant="secondary" disabled={refreshing.isLoading || isReading(data) || change.busy || change.notKnown} onClick={() => void readAgain()}>{fill("Read again")}</Button>
          <Button type="button" size="sm" disabled={sending || whyNotAdd(data) !== null} onClick={() => show("add")}><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{fill("Add a key")}</Button>
        </span>
      </div>
      <FormError message={readRefused ? (isLost(readRefused) ? fill(READ_LOST) : refusalText(readRefused, fill, language)) : query.isError ? fill("The card could not be read again. This is how it stood before.") : null} />
      {open === null && problem}
      <Latest data={data} />
      <StateNote data={data} />
      {data.people.length > 0 && (
        <ul aria-label={fill("People and their keys")} className="m-0 flex list-none flex-col p-0">
          {data.people.map((person) => <PersonRow key={person.id} person={person} read={data.read_at !== null} remove={removeButton({ fingerprint: person.fingerprint, name: person.name })} />)}
        </ul>
      )}
      {data.state === "known" && data.people.length === 0 && data.other_keys.length === 0 && !data.other_keys_more && <p className="m-0 text-[13px] text-t2">{fill("No one is on the list, and there is no other key on this server.")}</p>}
      {(data.other_keys.length > 0 || data.other_keys_more > 0) && (
        <div className="flex flex-col gap-2 border-t border-line pt-3">
          <h4 className="m-0 text-[12.5px] font-semibold text-t2">{fill("Other keys on this server")}</h4>
          <ul aria-label={fill("Other keys on this server")} className="m-0 flex list-none flex-col p-0">
            {data.other_keys.map((row, index) => <OtherRow key={row.fingerprint ?? index} row={row} remove={row.fingerprint && removeButton({ fingerprint: row.fingerprint, name: row.label })} />)}
          </ul>
          {data.other_keys_more > 0 && <p className={`m-0 ${SMALL}`}>{fill(data.other_keys_more === 1 ? "and {n} more key that was not put there from the panel" : "and {n} more keys that were not put there from the panel", { n: data.other_keys_more })}</p>}
        </div>
      )}
      {open === "add" && <AddServerKey {...window} />}
      {open !== null && open !== "add" && <RemoveServerKey key={open.fingerprint} target={open} {...window} />}
    </>,
  );
}
