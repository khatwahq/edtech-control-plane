import { type FormEvent, type ReactNode, useState } from "react";

import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { SegmentField, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { LabeledSelect } from "@/components/ui/select-field";
import { LoadingLine } from "@/features/finance/expenses/states";
import { Code, PartNote } from "@/features/fleet/sheetParts";
import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { NewKeyFields } from "./KeyField";
import type { ServerKeys } from "./serverKeysApi";
import { CARD_NOT_READ, CARD_NOT_READ_ADD, CODE_AND_MAIL, CODE_MAIL_AND_ALERT, GIVES_SHELL, RSA_REFUSED, SESSION_STAYS, keyRefusal, namesIn, whyNotAdd, whyNotRemove } from "./serverKeysText";
import type { KeyChange } from "./useKeyChange";
import { useNewKey } from "./useNewKey";

interface WindowProps {
  label: string;
  data: ServerKeys;
  change: KeyChange;
  /** What came back instead of a yes: a refusal, or a lost answer. */
  problem: ReactNode;
  close: () => void;
  /** The read that the window began when it opened: nothing is chosen or said by an older one. */
  look: "reading" | "failed" | "ready";
  lookNow: () => void;
}

/** Puts one key on this server: of somebody on the list who has none here, or a new one. */
export function AddServerKey(props: WindowProps) {
  const fill = useFilledBoardText();
  return (
    <Dialog open onOpenChange={(open) => { if (!open) props.close(); }}>
      <SheetFrame title={fill("Put a key on {server}", { server: props.label })} description={fill("Puts one person's public key on this server.")}>
        {props.look === "ready" ? <AddKeyForm {...props} /> : props.look === "reading" ? <LoadingLine>{fill("Reading…")}</LoadingLine> : (
          <div className="flex flex-col items-start gap-2">
            <FormError message={fill(CARD_NOT_READ_ADD)} />
            <Button type="button" variant="secondary" size="compact" onClick={props.lookNow}>{fill("Read again")}</Button>
          </div>
        )}
      </SheetFrame>
    </Dialog>
  );
}

function AddKeyForm({ data, change, problem, close }: WindowProps) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const off = data.people.filter((person) => person.on_list && person.state === "off");
  const rsa = off.filter((person) => !person.can_add);
  const [way, setWay] = useState(off.length > 0 ? "list" : "new");
  const [picked, setPicked] = useState("");
  const [asked, setAsked] = useState(false);
  const fresh = useNewKey();
  const person = off.find((row) => row.id === picked && row.can_add);
  const isRsa = fresh.key.trim().startsWith("ssh-rsa ");
  const blocked = whyNotAdd(data, way === "list" ? person?.fingerprint : undefined);
  const reset = () => { setAsked(false); change.clear(); };

  async function submit(event: FormEvent) {
    event.preventDefault();
    setAsked(true);
    if (blocked) return;
    if (way === "list" ? !person : !fresh.ready || isRsa) return;
    const taken = await change.send(way === "list"
      ? { action: "add", key: { key_id: person!.id }, name: person!.name, fingerprint: person!.fingerprint }
      : { action: "add", key: fresh.body, name: fresh.body.name, fingerprint: null });
    if (taken) close();
  }
  const keyWrong = way === "new" ? (isRsa ? RSA_REFUSED : change.refused ? keyRefusal(change.refused) : null) : null;
  return (
    <SheetForm onSubmit={(event) => void submit(event)} busy={change.busy || change.notKnown} submit={fill("Add the key")} note={fill(CODE_MAIL_AND_ALERT)} blocked={blocked ? fill(blocked) : undefined}>
      <SegmentField label={fill("Where the key comes from")} value={way} onValueChange={(next) => { setWay(next); reset(); }}
        options={[{ value: "list", label: fill("From the list") }, { value: "new", label: fill("A new key") }]} />
      {way === "new" ? (
        <>
          <NewKeyFields value={fresh} asked={asked} refused={keyWrong} onType={change.clear} />
          <p className="m-0 text-[12.5px] leading-[1.65] text-t2">{fill("A new person joins the list too: every server prepared from now on gets this key.")}</p>
        </>
      ) : off.length === 0 ? (
        <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill("Nobody on the list is left to add here. Paste a new key instead.")}</p>
      ) : (
        <>
          <LabeledSelect label={fill("Person")} required value={person ? picked : ""} onValueChange={(next) => { setPicked(next); reset(); }}
            error={asked && !person ? fill("Choose a person first.") : null}
            options={[{ value: "", label: fill("Choose a person"), disabled: true }, ...off.map((row) => ({ value: row.id, label: row.can_add ? row.name : fill("{name} (RSA key, not accepted)", { name: row.name }), disabled: !row.can_add }))]} />
          {person && <div className="flex min-w-0 flex-col items-start gap-1 ar:[&>code]:text-end"><span className="text-[12px] text-t3">{fill("Key fingerprint")}</span><Code>{person.fingerprint}</Code></div>}
          {rsa.length > 0 && (
            <p className="m-0 text-[12.5px] leading-[1.65] text-t2">
              {fill("Servers take ed25519 and ecdsa keys only. An RSA key has to be replaced with a new one first: {names}.", { names: namesIn(rsa.map((row) => row.name), language) })}
            </p>
          )}
        </>
      )}
      <PartNote tone="info"><p className="m-0">{fill(GIVES_SHELL)}</p></PartNote>
      {!keyWrong && problem}
    </SheetForm>
  );
}

/** A key that stands on the server, as the remove window was opened on it. */
export interface Target { fingerprint: string; name: string | null }

/** Takes one key off this server, by its fingerprint. */
export function RemoveServerKey({ target, label, data, change, problem, close, look }: WindowProps & { target: Target }) {
  const fill = useFilledBoardText();
  const there = data.people.some((person) => person.fingerprint === target.fingerprint && person.state !== "off") || data.other_keys.some((key) => key.fingerprint === target.fingerprint);
  const onList = look === "ready" && data.people.some((person) => person.fingerprint === target.fingerprint && person.on_list);
  const blocked = look !== "ready" ? null : whyNotRemove(data) ?? (there ? null : "This key is not on the server any more.");
  async function confirm() {
    if (blocked) return;
    if (await change.send({ action: "remove", fingerprint: target.fingerprint })) close();
  }
  return (
    <AlertDialog open onOpenChange={(open) => { if (!open) close(); }}>
      <AlertDialogContent>
        <AlertDialogTitle>{target.name ? fill("Take the key of {name} off {server}?", { name: target.name, server: label }) : fill("Take this key off {server}?", { server: label })}</AlertDialogTitle>
        <AlertDialogDescription asChild>
          <div className="space-y-2">
            <p className="m-0"><Code>{target.fingerprint}</Code></p>
            <p className="m-0">{fill("Whoever holds this key cannot log in to this server with it any more.")}</p>
            <p className="m-0 font-semibold text-t1">{fill(SESSION_STAYS)}</p>
            {onList && <p className="m-0">{fill("The person stays on the list, so servers prepared for the first time still get the key. If they are leaving, remove them in Settings, Server access.")}</p>}
            <p className="m-0">{fill(CODE_AND_MAIL)}</p>
          </div>
        </AlertDialogDescription>
        {look === "failed" && <FormError message={fill(CARD_NOT_READ)} />}
        {problem}
        {blocked && <p className="m-0 text-[12.5px] leading-[1.6] text-warn-text">{fill(blocked)}</p>}
        <AlertDialogFooter>
          <AlertDialogCancel asChild><Button variant="ghost">{fill("Cancel")}</Button></AlertDialogCancel>
          <Button variant="dangerConfirm" disabled={look === "reading" || change.busy || change.notKnown || blocked !== null} onClick={() => void confirm()}>{fill(look === "reading" ? "Reading…" : "Remove the key")}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
