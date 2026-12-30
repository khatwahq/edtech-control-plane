import { type ReactNode, useId } from "react";

import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

import { FormError } from "./field";
import { Label, LabelRow } from "./label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./select";

/** Radix Select keeps "" for "nothing chosen"; an option whose value is "" is stored under this key instead. */
const EMPTY = "__empty__";

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

/**
 * A form's single choice, in the panel's select (32 px, Radix listbox). There is
 * no native select element anywhere in the panel; this replaces it, with "" allowed as an ordinary option value.
 */
export function SelectField({ value, onValueChange, options, id, className, disabled, "aria-label": label, "aria-describedby": describedBy }: {
  value: string;
  onValueChange: (value: string) => void;
  options: SelectOption[];
  id?: string;
  className?: string;
  disabled?: boolean;
  "aria-label"?: string;
  "aria-describedby"?: string;
}) {
  const { dir } = useT();
  return (
    <Select dir={dir} value={value === "" ? EMPTY : value} disabled={disabled}
      onValueChange={(next) => onValueChange(next === EMPTY ? "" : next)}>
      <SelectTrigger id={id} aria-label={label} aria-describedby={describedBy} className={cn(className ?? "w-full", value === "" && options.some((option) => option.value === "" && option.disabled) && "text-t3")}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem key={option.value || EMPTY} value={option.value || EMPTY} disabled={option.disabled}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/** A labelled SelectField, spaced as Field: the label above, the help below. */
export function LabeledSelect({ label, hint, error, wrapperClassName = "flex flex-col gap-1.5", labelClassName, required, manage, ...props }: Omit<Parameters<typeof SelectField>[0], "id" | "aria-label"> & {
  label: string;
  hint?: string;
  error?: string | null;
  wrapperClassName?: string;
  labelClassName?: string;
  required?: boolean;
  /** At the end of the label's row: the link to the list the choices are kept in. */
  manage?: ReactNode;
}) {
  const id = useId();
  return (
    <div className={wrapperClassName}>
      <LabelRow end={manage}><Label htmlFor={id} className={labelClassName} required={required}>{label}</Label></LabelRow>
      <SelectField id={id} aria-describedby={hint || error ? `${id}-hint` : undefined} className="w-full" {...props} />
      <FormError id={`${id}-hint`} message={error} />
      {hint && !error && <p id={`${id}-hint`} className="m-0 text-[12px] leading-normal text-t3">{hint}</p>}
    </div>
  );
}
