import { type FormEvent, useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { type FilledText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { useSendLibraryKey } from "./libraryKeyApi";

/** Password managers and the browser's own help stay out of the field. */
const LEFT_ALONE = { autoComplete: "off", autoCorrect: "off", autoCapitalize: "off", spellCheck: false, "data-1p-ignore": "", "data-bwignore": "", "data-lpignore": "true", "data-form-type": "other" } as const;

/**
 * The fallback where VStream gives the panel no key for this library by itself (Supervisor, 30 Dec 21:35): an Owner pastes
 * it once. The value lives in the input alone: it is read when the form is sent, and the input is emptied at that moment,
 * whatever the answer will be. To remove the fallback, delete this file, libraryKeyApi.ts, their test and the one place in
 * VideoLibraryCard.tsx.
 */
export function LibraryKeyField({ clientId, action, version, busy, words }: {
  clientId: string; action: "setup" | "rotate"; version: number; busy: boolean; /** A refusal in words. */ words: (error: unknown, fill: FilledText) => string;
}) {
  const fill = useFilledBoardText();
  const id = useId();
  const { send } = useSendLibraryKey(clientId);
  const [empty, setEmpty] = useState(false);
  const [refused, setRefused] = useState<{ code?: string; status?: number } | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const field = event.currentTarget.elements.namedItem("library_key") as HTMLInputElement;
    const value = field.value.trim(); // the spaces and the line ends that a copy takes along
    field.value = "";
    setRefused(null);
    setEmpty(!value);
    if (!value) return field.focus();
    const sent = send({ clientId, action, version }, value);
    const error = (await sent)?.error ?? null;
    setRefused(error?.code === "invalid" ? { ...error, code: "invalid_library_key" } : error); // the key is the only thing typed here: one too long fails the form's check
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
      {refused && !busy && <p role="alert" className="m-0 text-bad">{words(refused, fill)}{refused.code !== "owner_required" && ` ${fill("The field was emptied. Paste the key again.")}`}</p>}
    </form>
  );
}
