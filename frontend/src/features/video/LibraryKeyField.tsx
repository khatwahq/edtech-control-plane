import { type FormEvent, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { useSendLibraryKey } from "./libraryKeyApi";

export interface KeyRefusal { code?: string; status?: number }

/** Password managers and the browser's own help stay out of the field. "off" is not kept for a password: "new-password" is what fills in no saved one. */
const LEFT_ALONE = { autoComplete: "new-password", autoCorrect: "off", autoCapitalize: "off", spellCheck: false, "data-1p-ignore": "", "data-bwignore": "", "data-lpignore": "true", "data-form-type": "other" } as const;

/**
 * The fallback where VStream gives the panel no key for this library by itself (Supervisor, 30 Dec 21:35): an Owner pastes
 * it once. The value lives in the input alone: it is read when the form is sent, and the input is emptied at that moment,
 * whatever the answer will be. A refusal is the card's to say, as the read after it may take this field away. To remove the
 * fallback, delete this file, libraryKeyApi.ts, their test and its places in VideoLibraryCard.tsx (the field and `keyNotice`).
 */
export function LibraryKeyField({ clientId, action, version, busy, answered }: {
  clientId: string; action: "setup" | "rotate"; version: number; busy: boolean; /** Null when a key is on its way; then why it was refused, if it was. Never the value. */ answered: (error: KeyRefusal | null) => void;
}) {
  const fill = useFilledBoardText();
  const id = useId();
  const { send } = useSendLibraryKey(clientId);
  const [empty, setEmpty] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const field = event.currentTarget.elements.namedItem("library_key") as HTMLInputElement;
    const value = field.value.trim(); // the spaces and the line ends that a copy takes along
    field.value = "";
    setEmpty(!value);
    if (!value) return field.focus();
    answered(null);
    const sent = send({ clientId, action, version }, value);
    const answer = await sent;
    const error = answer ? answer.error ?? null : { code: "job_active", status: 409 }; // not sent at all: another request was quicker
    answered(error?.code === "invalid" ? { ...error, code: "invalid_library_key" } : error); // the key is the only thing typed here: one too long fails the form's check
  }

  return (
    <form autoComplete="off" onSubmit={(event) => void submit(event)} className="flex flex-col gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-[12.5px] leading-[1.7] text-t2">
      <p className="m-0">{fill("In VStream's dashboard, open this library and make an API key for it alone, not the account's key. Then paste it here, once.")}</p>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={id} className="font-medium text-t1">{fill("The library's key")}</label>
        <div className="flex flex-wrap items-center gap-2">
          <Input {...LEFT_ALONE} id={id} name="library_key" type="password" required dir="ltr" aria-describedby={`${id}-note`} className="w-full max-w-[360px] font-mono" />
          <Button type="submit" size="compact" disabled={busy}>{fill("Send the key")}</Button>
        </div>
        <span id={`${id}-note`} className="text-t3">{fill("It goes to the client's servers. Until then the panel keeps it sealed, for ten minutes at most.")}</span>
      </div>
      {empty && <p role="alert" className="m-0 text-bad">{fill("The field was empty, so nothing was sent. Paste the library's key first.")}</p>}
    </form>
  );
}
