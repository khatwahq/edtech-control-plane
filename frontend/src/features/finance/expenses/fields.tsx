import { Check, ChevronDown } from "lucide-react";
import { forwardRef, type InputHTMLAttributes, type ReactNode } from "react";

import { LabelRow } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

/** The boards' field: a 12.5 px label (a muted star when required), the control, then a hint or the problem under it. */
export function V2Field({ label, required, hint, error, htmlFor, manage, children, className }: {
  label: ReactNode; required?: boolean; hint?: ReactNode; error?: string | null; htmlFor?: string; /** At the end of the label's row: the link to the list the choices are kept in. */ manage?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <div className={cn("flex w-full min-w-0 flex-col gap-1.5", className)}>
      <LabelRow end={manage}><label htmlFor={htmlFor} className="text-[12.5px] font-medium text-t2">{label}{required && <span className="ms-1 text-t3">*</span>}</label></LabelRow>
      {children}
      {error ? <p role="alert" className="m-0 text-[12.5px] leading-[1.5] text-bad">{error}</p> : hint ? <p className="m-0 text-[12.5px] leading-[1.5] text-t3">{hint}</p> : null}
    </div>
  );
}

export const FIELD = "flex h-8 w-full items-center gap-2 rounded-md border border-line-panel bg-surface px-2.5 text-[13.5px] text-t1 outline-none placeholder:text-t3 focus-within:border-primary focus-within:shadow-field-focus focus:border-primary focus:shadow-field-focus aria-[invalid=true]:border-bad disabled:opacity-55";

export const V2Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { mono?: boolean }>(({ className, mono, ...props }, ref) => (
  <input ref={ref} type="text" className={cn(FIELD, mono && "font-mono tabular-nums", className)} {...props} />
));
V2Input.displayName = "V2Input";

/** The boards' select: the same 32 px field with a chevron on the end; the list is the panel's. */
export function V2Select({ value, onValueChange, options, placeholder, label, invalid, id, icon, disabled }: {
  value: string; onValueChange: (value: string) => void; options: { value: string; label: ReactNode; hint?: string }[]; placeholder?: string; label: string; invalid?: boolean; id?: string; icon?: ReactNode; disabled?: boolean;
}) {
  const { dir } = useT();
  const chosen = options.find((option) => option.value === value);
  return (
    <Select dir={dir} value={value} onValueChange={onValueChange} disabled={disabled}>
      <SelectTrigger id={id} aria-label={label} aria-invalid={invalid || undefined} className={cn(FIELD, "justify-between py-0 shadow-none [&>span:first-child]:min-w-0 [&>svg]:hidden")}>
        <SelectValue dir={dir} placeholder={<span className="text-t3">{placeholder}</span>}>
          <span className="flex min-w-0 items-center gap-2">{icon}<span dir="auto" className="min-w-0 truncate">{chosen?.label}</span></span>
        </SelectValue>
        <span className="ms-auto inline-flex shrink-0"><ChevronDown aria-hidden="true" strokeWidth={1.75} className="size-3.5 text-t3" /></span>
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}
      </SelectContent>
    </Select>
  );
}

/** A row of the boards' lists: one line with a check on the chosen one. */
export function Checked({ on }: { on: boolean }) {
  return on ? <Check aria-hidden="true" strokeWidth={2} className="size-3.5 text-primary-text" /> : null;
}

