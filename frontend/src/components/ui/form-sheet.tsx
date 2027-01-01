import * as DialogPrimitive from "@radix-ui/react-dialog";
import { Lock, X } from "lucide-react";
import { createContext, type FormEvent, type ReactNode, useContext, useId } from "react";

import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

import { Button } from "./button";
import { FormError } from "./field";
import { Label } from "./label";
import { SegmentedControl, type SegmentOption } from "./segmented-control";

/** True inside a sheet: one opened from it (a credit note from its invoice) lies over it without a second scrim. */
const InSheet = createContext(false);

/**
 * The side sheet every money form opens in, drawn as the panel-v2 board "Expenses, add": 540 px on the end side of the
 * content card, a header with the title and a close button, a body that scrolls, and a footer that stays. The scrim
 * covers the content card and leaves the sidebar. Goes inside a Dialog, whose trigger opens it.
 */
export function SheetFrame({ title, description, onCloseAutoFocus, children }: {
  title: string;
  /** For screen readers: what the sheet is for. */
  description: string;
  /** Where the focus goes when the sheet closes, for one that no button on the page opened. */
  onCloseAutoFocus?: (event: Event) => void;
  children: ReactNode;
}) {
  const { t } = useT();
  const nested = useContext(InSheet);
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className={cn("fixed inset-2 z-50 rounded-2xl lg:start-[232px]", !nested && "bg-(--scrim)")} />
      <DialogPrimitive.Content onOpenAutoFocus={restOnSheet} onCloseAutoFocus={onCloseAutoFocus}
        className="fixed bottom-2 end-2 top-2 z-50 flex w-[540px] max-w-[calc(100vw-16px)] flex-col overflow-hidden rounded-e-2xl border-s border-line-panel bg-raised text-t2 shadow-float outline-none max-[556px]:rounded-s-2xl">
        <div className="flex items-start gap-3 border-b border-line px-6 py-5">
          <DialogPrimitive.Title className="m-0 min-w-0 text-[18px] font-semibold leading-[1.3] en:tracking-[-0.02em] text-t1">{title}</DialogPrimitive.Title>
          <DialogPrimitive.Description className="sr-only">{description}</DialogPrimitive.Description>
          <DialogPrimitive.Close asChild>
            <Button type="button" variant="ghost" size="icon" className="ms-auto size-6 shrink-0 text-t2" aria-label={t("common.close")}><X aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
          </DialogPrimitive.Close>
        </div>
        <InSheet.Provider value={true}>{children}</InSheet.Provider>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}

/** Opening a sheet does not open its first list or start on the close button: the focus rests on the sheet. */
function restOnSheet(event: Event) {
  event.preventDefault();
  (event.currentTarget as HTMLElement | null)?.focus();
}

/** The part of a sheet that scrolls. */
export function SheetBody({ children }: { children: ReactNode }) {
  return <div className="flex min-h-0 flex-1 flex-col gap-[18px] overflow-y-auto px-6 py-5">{children}</div>;
}

export function SheetFooter({ children }: { children: ReactNode }) {
  return <div className="flex flex-col gap-3.5 border-t border-line px-6 py-4">{children}</div>;
}

/** A sheet's form: the fields scroll; the refusal, the note with the lock, Cancel and the action stay in view. */
export function SheetForm({ onSubmit, note, error, submit, busy, disabled, blocked, children }: {
  onSubmit: (event: FormEvent) => void;
  /** What saving means, beside the lock: it cannot be edited, it asks for a code. */
  note?: ReactNode;
  error?: string | null;
  submit: ReactNode;
  busy?: boolean;
  /** Nothing to save yet. */
  disabled?: boolean;
  /** Why it cannot be saved now: the action is off, and this is said beside it. */
  blocked?: string;
  children?: ReactNode;
}) {
  const { t } = useT();
  const why = useId();
  return (
    <form onSubmit={onSubmit} noValidate className="flex min-h-0 flex-1 flex-col">
      <SheetBody>{children}</SheetBody>
      <SheetFooter>
        <FormError message={error} />
        {note && (
          <div className="flex items-start gap-2.5 text-meta leading-[1.6] text-t2">
            <Lock aria-hidden="true" strokeWidth={1.75} className="mt-1 size-3 flex-none text-t3" /><div className="min-w-0">{note}</div>
          </div>
        )}
        <div className="flex flex-wrap items-center justify-end gap-2">
          {blocked && <p id={why} className="m-0 me-auto text-[12.5px] leading-[1.6] text-warn-text">{blocked}</p>}
          <DialogPrimitive.Close asChild><Button type="button" variant="secondary" size="large">{t("common.cancel")}</Button></DialogPrimitive.Close>
          <Button type="submit" size="large" disabled={busy || disabled || Boolean(blocked)} aria-describedby={blocked ? why : undefined}>{submit}</Button>
        </div>
      </SheetFooter>
    </form>
  );
}

/** Two short fields side by side, as the board pairs them; one under the other on a phone. */
export function FieldPair({ children }: { children: ReactNode }) {
  return <div className="grid items-start gap-x-3.5 gap-y-[18px] sm:grid-cols-2">{children}</div>;
}

/** A form's small choice as a segmented control, with its label above and what is wrong, or the help, below. */
export function SegmentField({ label, value, onValueChange, options, hint, error, required, className }: {
  label: string; value: string; onValueChange: (value: string) => void; options: SegmentOption[]; hint?: string; error?: string | null; required?: boolean; className?: string;
}) {
  const id = useId();
  return (
    <div className={cn("flex w-full min-w-0 flex-col items-start gap-1.5", className)}>
      <Label asChild required={required}><span>{label}</span></Label>
      <SegmentedControl label={label} value={value} onValueChange={onValueChange} options={options} className="max-w-full flex-wrap" />
      <FormError id={`${id}-hint`} message={error} />
      {hint && !error && <p className="m-0 text-[12px] leading-normal text-t3">{hint}</p>}
    </div>
  );
}
