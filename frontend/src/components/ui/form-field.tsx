import { cloneElement, isValidElement, useId, type ReactElement, type ReactNode } from "react";
import { TriangleAlert } from "lucide-react";

import { cn } from "@/lib/utils";

import { LabelRow } from "./label";

/**
 * Panel v2 field (design "Controls" Forms): the label above (12.5 px, 500), the control, then help (12 px) below. An error
 * REPLACES the help and carries a warning icon (colour is never the only signal). The single child gets the id,
 * aria-describedby and aria-invalid, so a screen reader hears the help or the error with the field.
 */
export function FormField({ label, required, requiredLabel, help, error, manage, children, className }: {
  label: string;
  required?: boolean;
  /** The accessible word for the asterisk ("required"). */
  requiredLabel?: string;
  help?: ReactNode;
  error?: ReactNode;
  /** At the end of the label's row: the link to the list the choices are kept in. */
  manage?: ReactNode;
  children: ReactElement<{ id?: string; "aria-describedby"?: string; "aria-invalid"?: boolean }>;
  className?: string;
}) {
  const id = useId();
  const noteId = `${id}-note`;
  const note = error ?? help;
  const control = isValidElement(children)
    ? cloneElement(children, { id, "aria-describedby": note ? noteId : undefined, ...(error ? { "aria-invalid": true } : {}) })
    : children;
  return (
    <div className={cn("flex w-full min-w-0 flex-col gap-1.5", className)}>
      <LabelRow end={manage}><label htmlFor={id} className="text-[12.5px] font-medium text-t2">
        {label}
        {required && <span className="text-t3"> <span aria-hidden="true">*</span>{requiredLabel && <span className="sr-only">{requiredLabel}</span>}</span>}
      </label></LabelRow>
      {control}
      {error ? (
        <div id={noteId} role="alert" className="flex items-center gap-[5px] text-[12px] leading-normal text-bad">
          <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="size-[13px] shrink-0" />{error}
        </div>
      ) : help ? <div id={noteId} className="text-[12px] leading-normal text-t3">{help}</div> : null}
    </div>
  );
}

const SHELL = "flex h-8 w-full items-center gap-2 rounded-md border bg-surface px-2.5 text-[13.5px] ar:text-[14px] text-t1 transition-colors focus-within:border-primary focus-within:shadow-field-focus has-[:disabled]:opacity-50";

/**
 * The v2 text control: 32 px, radius 7, hairline border; it turns blue (border plus a 3 px tint) only on focus. `mono` is for
 * addresses, numbers and codes (Geist Mono, left to right); `prefix` is a fixed part such as the country code "+20".
 */
export function TextControl({ className, invalid, mono, prefix, ...props }: React.InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean; mono?: boolean; prefix?: string }) {
  const bad = invalid || props["aria-invalid"];
  return (
    <div className={cn(SHELL, bad ? "border-bad" : "border-line-panel", className)}>
      {prefix && <span dir="ltr" className="me-0.5 border-e border-line pe-2 font-mono text-[12.5px] text-t3 [unicode-bidi:isolate]">{prefix}</span>}
      <input type="text" aria-invalid={bad || undefined}
        className={cn("min-w-0 flex-1 bg-transparent outline-none placeholder:text-t3 disabled:cursor-not-allowed", mono && "font-mono [direction:ltr] [unicode-bidi:isolate]")}
        {...props} />
    </div>
  );
}

/** The v2 multi-line field: the same border and focus, 72 px minimum, 13.5 px on a 1.6 line. */
export function TextAreaControl({ className, invalid, ...props }: React.TextareaHTMLAttributes<HTMLTextAreaElement> & { invalid?: boolean }) {
  const bad = invalid || props["aria-invalid"];
  return (
    <textarea aria-invalid={bad || undefined}
      className={cn("min-h-[72px] w-full resize-none rounded-md border bg-surface px-2.5 py-2 text-[13.5px] ar:text-[14px] leading-[1.6] text-t1 transition-colors placeholder:text-t3 focus-visible:border-primary focus-visible:shadow-field-focus focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50", bad ? "border-bad" : "border-line-panel", className)}
      {...props} />
  );
}
