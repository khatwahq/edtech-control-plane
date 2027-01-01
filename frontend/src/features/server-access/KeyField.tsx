import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { isPrivateKey } from "./keyText";
import type { useNewKey } from "./useNewKey";

/** The two fields of a new key, on Server access and on a server's own card. */
export function NewKeyFields({ value, asked, refused, onType }: {
  value: ReturnType<typeof useNewKey>;
  /** The form was sent once: what is missing is said. */
  asked: boolean;
  /** What is wrong with the key by the server or the form, when the field itself finds nothing. */
  refused: string | null;
  onType: () => void;
}) {
  const fill = useFilledBoardText();
  const wrong = value.problem ?? refused ?? (asked && !value.key.trim() ? "Paste the key." : null);
  const typeKey = (text: string) => { value.typeKey(text); onType(); };
  return (
    <>
      <Field label={fill("Whose key is it?")} required error={asked && !value.name.trim() ? fill("Write the person's name.") : null}>
        <Input dir="auto" maxLength={80} autoComplete="off" value={value.name} onChange={(event) => { value.typeName(event.target.value); onType(); }} />
      </Field>
      <Field label={fill("The public key")} required error={wrong && fill(wrong)} hint={fill("One line that starts with ssh-ed25519. The person makes it on their own computer and sends you only the file that ends in .pub.")}>
        <Textarea dir="ltr" rows={5} spellCheck={false} autoComplete="off" value={value.key} className="break-all font-mono text-[12.5px]"
          onPaste={(event) => { const text = event.clipboardData.getData("text"); if (isPrivateKey(text)) { event.preventDefault(); typeKey(text); } }}
          onChange={(event) => typeKey(event.target.value)} />
      </Field>
    </>
  );
}
