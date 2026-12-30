import { CircleAlert, CircleCheck, TriangleAlert } from "lucide-react";
import { type ReactNode, useId } from "react";

import { Input } from "@/components/ui/input";
import { PREPARE_FAILURE_TEXT, prepareFailureText } from "@/features/fleet/prepareCodes";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { refusalWords } from "./wizardSteps";

const NOTE = { ok: ["bg-ok-tint", "text-ok-text", CircleCheck], warn: ["bg-warn-tint", "text-warn-text", TriangleAlert], bad: ["bg-bad-tint", "text-bad", CircleAlert] } as const;

export function Note({ tone, title, children, role }: { tone: keyof typeof NOTE; title: string; children?: ReactNode; role?: "alert" | "status" }) {
  const [box, mark, Icon] = NOTE[tone];
  return (
    <div role={role} className={cn("flex items-start gap-2.5 rounded-lg px-3.5 py-3 text-[13px] leading-[1.6] text-t1", box)}>
      <Icon aria-hidden="true" strokeWidth={1.75} className={cn("mt-[3px] size-4 flex-none", mark)} />
      <div className="min-w-0"><p className="m-0 font-medium">{title}</p>{children && <div className="text-t2">{children}</div>}</div>
    </div>
  );
}

/** A public value in full; one click selects all of it (the panel makes no clipboard call). */
export const Whole = ({ children }: { children: string }) => <Mono className="block select-all whitespace-normal break-all rounded-lg bg-soft px-3 py-2.5 text-[12.5px] text-t1">{children}</Mono>;

/** A refusal in words: the caller's own for a code, then the wizard's, then Prepare's. */
export function Problem({ error, words = {} }: { error: unknown; words?: Record<string, string> }) {
  const tx = useBoardText();
  const { language } = useT();
  if (!error) return null;
  const { code } = error as Partial<ApiError>;
  const known = (code && Object.hasOwn(words, code) ? words[code] : null) ?? refusalWords(code) ?? (code && Object.hasOwn(PREPARE_FAILURE_TEXT, code) ? prepareFailureText(code) : undefined);
  return <p role="alert" className="m-0 text-[13px] text-bad">{known ? tx(known) : language === "ar" ? tx("That did not work. Try again.") : describeApiError(error)}</p>;
}

/** The server's name typed by hand: the last check before something runs on it. */
export function Typed({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const tx = useBoardText();
  const id = useId();
  return (
    <div className="flex max-w-[360px] flex-col gap-1.5">
      <label htmlFor={id} className="text-[12.5px] font-medium text-t2">{tx("Type the server's name to confirm")} <Mono className="text-[12px] text-t3">{label}</Mono></label>
      <Input id={id} dir="ltr" autoComplete="off" spellCheck={false} value={value} onChange={(event) => onChange(event.target.value)} />
    </div>
  );
}
