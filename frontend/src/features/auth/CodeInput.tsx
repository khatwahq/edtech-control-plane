import { type ComponentProps, useState } from "react";

import { cn } from "@/lib/utils";

import { CODE_LENGTH, codeDigits } from "./code";

/**
 * The 6-digit code as six boxes (Screen 30). It is one ordinary field, laid unseen over the drawn boxes, so pasting, the
 * phone's own code suggestion, a screen reader and the form's data all work as with any other field. In Arabic the boxes
 * stand at the left on every page, as the board draws them (`me` is the right side here: the boxes run left to right).
 */
export function CodeInput({ value, onChange, className, ...props }: { value: string; onChange: (code: string) => void } & Omit<ComponentProps<"input">, "value" | "onChange" | "type" | "maxLength">) {
  const [focused, setFocused] = useState(false);
  const at = Math.min(value.length, CODE_LENGTH - 1);
  return (
    <span dir="ltr" className={cn("relative flex w-full max-w-[314px] gap-1.5 rtl:me-auto sm:gap-2.5", className)}>
      {Array.from({ length: CODE_LENGTH }, (_, index) => (
        <span key={index} aria-hidden="true"
          className={cn("flex h-[52px] min-w-0 flex-1 items-center justify-center rounded-[9px] border bg-surface font-mono text-[22px] font-medium text-t1", focused && index === at ? "border-primary shadow-field-focus" : "border-line-panel")}>
          {value[index] ?? ""}
        </span>
      ))}
      <input {...props} value={value} inputMode="numeric" autoComplete="one-time-code"
        onChange={(event) => onChange(codeDigits(event.target.value))}
        onFocus={() => setFocused(true)} onBlur={() => setFocused(false)}
        // the boxes show no caret: a digit always goes after the last one, or replaces what is selected
        onSelect={({ currentTarget: field }) => { if (field.selectionStart === field.selectionEnd && field.selectionEnd !== field.value.length) field.setSelectionRange(field.value.length, field.value.length); }}
        className="absolute inset-0 size-full cursor-text bg-transparent text-transparent caret-transparent opacity-0 outline-none" />
    </span>
  );
}
