import { useRef, useState } from "react";

import { useAppDispatch } from "@/app/hooks";

import { isLost } from "./keyText";
import { keysSince, type LastChange, type NewKey, type ServerKeys, useAddServerKeyMutation, useRemoveServerKeyMutation } from "./serverKeysApi";
import type { LostRead } from "./serverKeysText";

/** One change as the person asked for it. `name` and `fingerprint` tell it from others after a lost answer. */
export type Wanted =
  | { action: "add"; key: NewKey; name: string; fingerprint: string | null }
  | { action: "remove"; fingerprint: string };

/** The last change, and how each person's key stood, before the press. */
interface Before { stamp: string; states: Record<string, string> }
const stampOf = (change: LastChange | null) => (change ? `${change.at} ${change.action} ${change.fingerprint}` : "");
const isIt = (change: LastChange, wanted: Wanted) => change.action === wanted.action
  && (wanted.fingerprint !== null ? change.fingerprint === wanted.fingerprint : wanted.action === "add" && change.name === wanted.name);

const AFTER = { add: ["adding", "on", "waiting", "unclear"], remove: ["removing", "off", "unclear"] };
/** Whether the key itself has come to stand as the request makes it: the last change may be somebody else's, of another key. One that stood so before says nothing. */
function standsSo(now: ServerKeys, wanted: Wanted, before: Before["states"]): boolean {
  const row = now.people.find((person) => (wanted.fingerprint !== null ? person.fingerprint === wanted.fingerprint : wanted.action === "add" && person.name === wanted.name && !Object.hasOwn(before, person.id)));
  if (row) return AFTER[wanted.action].includes(row.state) && before[row.id] !== row.state;
  return wanted.action === "remove" && now.state === "known" && !now.other_keys.some((key) => key.fingerprint === wanted.fingerprint);
}

/**
 * Sends one change of a server's keys at a time. It lives in the card, above the windows, so a window that is closed and
 * opened again cannot send a second one. After a lost answer nothing is sent until a new read has said how it stands.
 */
export function useKeyChange(serverId: string, data: ServerKeys | undefined) {
  const [add] = useAddServerKeyMutation();
  const [remove] = useRemoveServerKeyMutation();
  const dispatch = useAppDispatch();
  const under = useRef(false); // at once: several presses may come before `busy` is on the page
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<unknown>(null);
  const [lost, setLost] = useState<{ wanted: Wanted; before: Before; read: LostRead } | null>(null);
  const notKnown = lost?.read === "reading" || lost?.read === "failed";

  async function once(work: () => Promise<boolean>) {
    if (under.current) return false;
    under.current = true;
    setBusy(true);
    try { return await work(); } finally { under.current = false; setBusy(false); }
  }
  async function findOut(wanted: Wanted, before: Before) {
    setLost({ wanted, before, read: "reading" });
    const now = await dispatch(keysSince(serverId, Date.now()));
    const change = now?.last_change ?? null;
    const changed = stampOf(change) !== before.stamp;
    const taken = now !== null && ((changed && change !== null && isIt(change, wanted)) || standsSo(now, wanted, before.states));
    setLost(taken ? null : { wanted, before, read: !now ? "failed" : changed ? "other" : "not_taken" });
    return taken;
  }
  return {
    busy, refused, lost: lost?.read ?? null, notKnown,
    /** true: the panel has taken it. How it ends is on the card. */
    send: (wanted: Wanted) => (notKnown ? Promise.resolve(false) : once(async () => {
      const before = { stamp: stampOf(data?.last_change ?? null), states: Object.fromEntries(data?.people.map((person) => [person.id, person.state]) ?? []) };
      setRefused(null);
      setLost(null);
      const { error } = wanted.action === "add" ? await add({ serverId, key: wanted.key }) : await remove({ serverId, fingerprint: wanted.fingerprint });
      if (!error) return true;
      if (isLost(error)) return findOut(wanted, before);
      setRefused(error);
      return false;
    })),
    /** Asks again how a lost one stands. It sends no change. */
    lookAgain: () => (lost ? once(() => findOut(lost.wanted, lost.before)) : Promise.resolve(false)),
    clear: () => {
      setRefused(null);
      if (!notKnown) setLost(null);
    },
  };
}
export type KeyChange = ReturnType<typeof useKeyChange>;
