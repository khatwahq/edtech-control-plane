import { cloneElement, isValidElement, useId, type ReactElement, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * Panel v2 field (design "Controls" Forms): the label above, help below, and an error that REPLACES the help. The control is
 * 32 px high with 7 px corners; it turns blue only on focus. The single child gets the id, and aria-describedby / aria-invalid
 * so a screen reader hears the help or the error with the field.
 */
export function FormField({ label, required, requiredLabel, help, error, children, className }: {
  label: string;
  required?: boolean;
  /** The accessible word for the asterisk ("required"). */
  requiredLabel?: string;
  help?: ReactNode;
  error?: ReactNode;
  children: ReactElement<{ id?: string; "aria-describedby"?: string; "aria-invalid"?: boolean; invalid?: boolean }>;
  className?: string;
}) {
  const id = useId();
  const noteId = `${id}-note`;
  const note = error ?? help;
  const control = isValidElement(children)
    ? cloneElement(children, { id, "aria-describedby": note ? noteId : undefined, ...(error ? { "aria-invalid": true } : {}) })
    : children;
  return (
    <div className={cn("flex min-w-0 flex-col gap-1.5", className)}>
      <label htmlFor={id} className="text-meta font-medium text-t2">
        {label}
        {required && <span className="text-t3"> <span aria-hidden="true">*</span>{requiredLabel && <span className="sr-only">{requiredLabel}</span>}</span>}
      </label>
      {control}
      {note && <p id={noteId} role={error ? "alert" : undefined} className={cn("m-0 text-meta", error ? "text-bad" : "text-t3")}>{note}</p>}
    </div>
  );
}

/** The v2 text control: 32 px, radius 7, hairline border, blue only on focus. Pass `leading` for a fixed prefix ("+20"). */
export function TextControl({ className, invalid, ...props }: React.InputHTMLAttributes<HTMLInputElement> & { invalid?: boolean }) {
  return (
    <input
      type="text"
      aria-invalid={invalid || props["aria-invalid"] || undefined}
      className={cn(
        "h-8 w-full rounded-md border bg-surface px-2.5 text-[13.5px] text-t1 transition-colors placeholder:text-t3 focus-visible:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:bg-soft disabled:text-t3",
        invalid || props["aria-invalid"] ? "border-bad" : "border-line-panel",
        className,
      )}
      {...props}
    />
  );
}
