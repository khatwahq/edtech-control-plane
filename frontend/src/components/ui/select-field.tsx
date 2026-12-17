import { type ReactNode, useId } from "react";

import { cn } from "@/lib/utils";

import { LABEL_COLON } from "./field";
import { Label } from "./label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./select";

/** Radix Select keeps "" for "nothing chosen"; an option whose value is "" is stored under this key instead. */
const EMPTY = "__empty__";

export interface SelectOption {
  value: string;
  label: string;
  content?: ReactNode;
  disabled?: boolean;
}

/**
 * A form's single choice, in the CRM's select (the FilterSelect trigger: h-12, full width, Radix listbox). There is
 * no native select element anywhere in the panel; this replaces it, with "" allowed as an ordinary option value.
 */
export function SelectField({ value, onValueChange, options, id, className, contentClassName, disabled, "aria-label": label, "aria-describedby": describedBy }: {
  value: string;
  onValueChange: (value: string) => void;
  options: SelectOption[];
  id?: string;
  className?: string;
  contentClassName?: string;
  disabled?: boolean;
  "aria-label"?: string;
  "aria-describedby"?: string;
}) {
  return (
    <Select value={value === "" ? EMPTY : value} disabled={disabled}
      onValueChange={(next) => onValueChange(next === EMPTY ? "" : next)}>
      <SelectTrigger id={id} aria-label={label} aria-describedby={describedBy} className={className ?? "h-12 w-full"}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent className={contentClassName}>
        {options.map((option) => (
          <SelectItem key={option.value || EMPTY} value={option.value || EMPTY} disabled={option.disabled} textValue={option.content ? option.label : undefined}>
            {option.content ?? option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/** A labelled SelectField, laid out like the CRM's leads SelectField (components/leads/SelectField.tsx): gap-2, h-10. */
export function LabeledSelect({ label, hint, wrapperClassName = "flex flex-col gap-2", labelClassName, colon = true, ...props }: Omit<Parameters<typeof SelectField>[0], "id" | "aria-label"> & {
  label: string;
  hint?: string;
  /** The CRM's form SelectField wraps in flex-col gap-2; its Activity filters wrap in space-y-2. */
  wrapperClassName?: string;
  /** The CRM's Activity filters give their labels text-sm font-medium (which also sets the 20px line height). */
  labelClassName?: string;
  /** The CRM's form colon (field.tsx LABEL_COLON); its filter labels have none. */
  colon?: boolean;
}) {
  const id = useId();
  return (
    <div className={wrapperClassName}>
      <Label htmlFor={id} className={cn(colon && LABEL_COLON, labelClassName)}>{label}</Label>
      <SelectField id={id} aria-describedby={hint ? `${id}-hint` : undefined} className="w-full h-10" {...props} />
      {hint && <p id={`${id}-hint`} className="text-sm text-muted-foreground">{hint}</p>}
    </div>
  );
}
