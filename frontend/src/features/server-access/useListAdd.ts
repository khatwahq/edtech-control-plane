import { useRef, useState } from "react";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { fingerprintOf } from "./fingerprint";
import { isLost } from "./keyText";
import { listSince, useAddAccessKeyMutation } from "./serverAccessApi";
import type { LostRead } from "./serverKeysText";

interface NewPerson { name: string; public_key: string }

/**
 * Puts one person's key on the list. It lives in the page, above the window, so a window that is closed and opened again
 * sends nothing before the list has said what became of a lost one: it is looked for by the key itself.
 */
export function useListAdd() {
  const fill = useFilledBoardText();
  const dispatch = useAppDispatch();
  const [add] = useAddAccessKeyMutation();
  const under = useRef(false); // at once: several presses may come before `busy` is on the page
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<unknown>(null);
  const [lost, setLost] = useState<{ body: NewPerson; read: LostRead; seen: string | null } | null>(null);
  const notKnown = lost?.read === "reading" || lost?.read === "failed";

  async function once(work: () => Promise<boolean>) {
    if (under.current) return false;
    under.current = true;
    setBusy(true);
    try { return await work(); } finally { under.current = false; setBusy(false); }
  }
  async function findOut(body: NewPerson) {
    setLost({ body, read: "reading", seen: null });
    const print = await fingerprintOf(body.public_key);
    const list = await dispatch(listSince(Date.now()));
    const found = print && list?.keys.find((key) => key.fingerprint === print);
    if (found) {
      setLost(null);
      toast.success(fill("No answer came back at first, but the key is on the list now, under the name {name}.", { name: found.name }));
      return true;
    }
    const seen = print ? null : list?.keys.find((key) => key.name === body.name)?.fingerprint ?? null; // without the fingerprint the name is all there is
    setLost({ body, read: !list ? "failed" : seen ? "same_name" : "not_taken", seen });
    return false;
  }
  return {
    busy, refused, notKnown, lost: lost?.read ?? null, seen: lost?.seen ?? null,
    /** true: the key is on the list. */
    send: (body: NewPerson) => (notKnown ? Promise.resolve(false) : once(async () => {
      setRefused(null);
      setLost(null);
      const { error } = await add(body);
      if (error) {
        if (isLost(error)) return findOut(body);
        setRefused(error);
        return false;
      }
      toast.success(fill("{name} is on the list.", { name: body.name }));
      return true;
    })),
    /** Asks again what became of a lost one. It sends nothing. */
    lookAgain: () => (lost ? once(() => findOut(lost.body)) : Promise.resolve(false)),
    clear: () => {
      setRefused(null);
      if (!notKnown) setLost(null);
    },
  };
}
export type ListAdd = ReturnType<typeof useListAdd>;
