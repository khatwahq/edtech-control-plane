import { useRef, useState } from "react";

import { useAppDispatch } from "@/app/hooks";

import { isLost } from "./keyText";
import { keysNow, keysSince, type LastChange, type NewKey, type ServerKeys, useAddServerKeyMutation, useRemoveServerKeyMutation } from "./serverKeysApi";
import type { LostRead } from "./serverKeysText";

/** One change as the person asked for it. The fingerprint tells it from others after a lost answer; the panel does not know it for a new person's key. */
export type Wanted =
  | { action: "add"; key: NewKey; name: string; fingerprint: string | null }
  | { action: "remove"; fingerprint: string };

/** The last change, and how each person's key stood, before the press. */
interface Before { change: LastChange | null; states: Record<string, string> }
const stampOf = (change: LastChange | null) => (change ? `${change.at} ${change.action} ${change.fingerprint}` : "");
/** The same key and the same action: whoever asked, the effect is the one that was wanted. */
const isIt = (change: LastChange, wanted: Wanted) => change.action === wanted.action && change.fingerprint === wanted.fingerprint;

const isAtWork = (change: LastChange | null) => change?.state === "queued" || change?.state === "running";

/** `unclear` is in neither: it does not say whose change has no sure end. */
const AFTER = { add: ["adding", "on", "waiting"], remove: ["removing", "off"] };
/** Whether the key itself has come to stand as the request makes it: the last change may be somebody else's, of another key. One that stood so before says nothing. */
function standsSo(now: ServerKeys, wanted: Wanted, before: Before["states"]): boolean {
  const row = now.people.find((person) => person.fingerprint === wanted.fingerprint);
  if (row) return AFTER[wanted.action].includes(row.state) && before[row.id] !== row.state;
  return wanted.action === "remove" && now.state === "known" && !now.other_keys.some((key) => key.fingerprint === wanted.fingerprint);
}

/** A new person's key is known by its name only, and somebody else may have added another key under that name: where there is one, its fingerprint. */
function sameName(now: ServerKeys, wanted: Wanted, before: Before): string | null {
  if (wanted.action !== "add" || wanted.fingerprint !== null) return null;
  const change = now.last_change;
  if (change && stampOf(change) !== stampOf(before.change) && change.action === "add" && change.name === wanted.name) return change.fingerprint;
  return now.people.find((person) => person.name === wanted.name && !Object.hasOwn(before.states, person.id))?.fingerprint ?? null;
}

/** What one read says of a request without an answer. */
function judge(now: ServerKeys, wanted: Wanted, before: Before): { taken: boolean; read: LostRead; seen: string | null } {
  const change = now.last_change;
  const changed = stampOf(change) !== stampOf(before.change);
  // its time moves when it ends: one that was at work before the press and is not any more is the older one
  const older = before.change !== null && isIt(before.change, wanted) && isAtWork(before.change) && !isAtWork(change);
  if ((changed && change !== null && isIt(change, wanted) && !older) || standsSo(now, wanted, before.states)) return { taken: true, read: "not_taken", seen: null };
  const seen = sameName(now, wanted, before);
  const row = now.people.find((person) => person.fingerprint === wanted.fingerprint);
  const unsure = (row?.state === "unclear" && before.states[row.id] !== "unclear") || (changed && change?.state === "unclear" && change.fingerprint === wanted.fingerprint);
  return { taken: false, read: seen ? "same_name" : unsure ? "unsure" : changed ? "other" : "not_taken", seen };
}

/**
 * Sends one change of a server's keys at a time. It lives in the card, above the windows, so a window that is closed and
 * opened again cannot send a second one. It belongs to the server it began with, and sends nothing to another. After a lost
 * answer nothing is sent until a new read has said how it stands; every later read of the page (`page`) is asked again,
 * because the request may still arrive.
 */
export function useKeyChange(serverId: string, page?: { data: ServerKeys | undefined; /** When it came. */ readAt: number | undefined }) {
  const [add] = useAddServerKeyMutation();
  const [remove] = useRemoveServerKeyMutation();
  const dispatch = useAppDispatch();
  const [own] = useState(serverId);
  const under = useRef(false); // at once: several presses may come before `busy` is on the page
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<unknown>(null);
  const [adding, setAdding] = useState(false);
  const [lost, setLost] = useState<{ wanted: Wanted; before: Before; read: LostRead; seen: string | null; /** When that was judged: an older read says nothing more. */ at: number } | null>(null);
  const later = lost && !busy && page?.data && (page.readAt ?? 0) > lost.at ? judge(page.data, lost.wanted, lost.before) : null;
  const arrived = later?.taken ?? false;
  const shown = arrived ? null : later ?? lost;
  const notKnown = shown?.read === "reading" || shown?.read === "failed";

  async function once(work: () => Promise<boolean>) {
    if (under.current) return false;
    under.current = true;
    setBusy(true);
    try { return await work(); } finally { under.current = false; setBusy(false); }
  }
  async function findOut(wanted: Wanted, before: Before) {
    setLost({ wanted, before, read: "reading", seen: null, at: Date.now() });
    const now = await dispatch(keysSince(serverId, Date.now()));
    const verdict = now && judge(now, wanted, before);
    const taken = verdict?.taken ?? false;
    setLost(taken ? null : { wanted, before, read: verdict?.read ?? "failed", seen: verdict?.seen ?? null, at: Date.now() });
    return taken;
  }
  return {
    busy, refused, /** What was refused is an adding. */ adding, lost: shown?.read ?? null, notKnown,
    /** The fingerprint of a key that may be the one that was sent. */
    seen: shown?.seen ?? null,
    /** A later read shows the change after all: the window goes, and `clear` forgets it. */
    arrived,
    /** true: the panel has taken it. How it ends is on the card. */
    send: (wanted: Wanted) => (notKnown || serverId !== own ? Promise.resolve(false) : once(async () => {
      const data = dispatch(keysNow(serverId)); // not what the page shows: it may be one read behind
      const before = { change: data?.last_change ?? null, states: Object.fromEntries(data?.people.map((person) => [person.id, person.state]) ?? []) };
      setRefused(null);
      setLost(null);
      setAdding(wanted.action === "add");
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
