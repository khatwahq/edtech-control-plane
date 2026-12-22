import { useId, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { Check, ChevronDown, Lock, Search } from "lucide-react";

import { cn } from "@/lib/utils";

import { Button } from "./button";

import { StatusBadge } from "./status-badge";
import { Popover, PopoverContent, PopoverTrigger } from "./popover";

export interface ChoiceOption {
  value: string;
  label: string;
  /** A mono hint after the label (a plan's "4 · 8 GB · 75 GB"); shown in the list, and in the closed field when chosen. */
  meta?: string;
  /** The catalog default gets a small "Default" badge. */
  isDefault?: boolean;
  locked?: boolean;
  lockedReason?: string;
}

/**
 * Select, and select with search (design "Controls" and "Smart forms"). Closed it is a 32 px field; open it is a floating list
 * (the only shadow in the panel) with a check mark on the chosen item, never a fill. A locked choice stays visible with a lock
 * and its reason. `search` adds the type-to-filter box (the rule is 8 or more items: ChoiceField decides). `footer` is the
 * "Manage plans in Settings" link: options live in Settings, a select never invents a value.
 */
export function SearchableSelect({ value, onValueChange, options, label, placeholder, search = false, searchLabel, noMatches, defaultLabel,
  footer, leading, triggerMeta, plainTrigger = false, defaultOpen = false, inline = false, disabled, disabledHint, invalid, id, "aria-describedby": describedBy, className }: {
  value: string;
  onValueChange: (value: string) => void;
  options: ChoiceOption[];
  label: string;
  placeholder: string;
  search?: boolean;
  searchLabel?: string;
  noMatches?: string;
  defaultLabel?: string;
  footer?: React.ReactNode;
  /** An icon before the chosen value (a provider's server icon). */
  leading?: React.ReactNode;
  /** Show only the chosen label in the closed field: no hint, no default badge (the open state of the board). */
  plainTrigger?: boolean;
  /** The hint shown at the end of the closed field (the chosen option's own meta by default). */
  triggerMeta?: string;
  /** Open on first render (the design sheet shows the open state). */
  defaultOpen?: boolean;
  /** Draw the open list in the page flow instead of floating (the design sheet's open state). */
  inline?: boolean;
  disabled?: boolean;
  /** A disabled select always says what it is waiting for ("Choose a provider first"). */
  disabledHint?: string;
  invalid?: boolean;
  id?: string;
  "aria-describedby"?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(() => (options.some((option) => option.meta) ? options.findIndex((option) => option.value === value) : -1));
  const listId = useId();
  const searchRef = useRef<HTMLInputElement>(null);
  const chosen = options.find((option) => option.value === value);
  const rich = options.some((option) => option.meta);
  const shown = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return needle ? options.filter((option) => `${option.label} ${option.meta ?? ""}`.toLowerCase().includes(needle)) : options;
  }, [options, query]);

  function choose(option: ChoiceOption) {
    if (option.locked) return;
    onValueChange(option.value);
    setOpen(false);
  }
  function onKeyDown(event: KeyboardEvent) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((current) => (current < 0 ? (step > 0 ? 0 : shown.length - 1) : (current + step + shown.length) % Math.max(shown.length, 1)));
    } else if (event.key === "Enter" && active >= 0 && shown[active]) {
      event.preventDefault();
      choose(shown[active]);
    }
  }

  const panel = (
    <>
        {search && (
          <div className="mb-1 flex h-8 items-center gap-2 border-b border-line px-2.5">
            <Search aria-hidden="true" className="size-3.5 shrink-0 text-t3" />
            <input ref={searchRef} type="text" role="searchbox" aria-label={searchLabel ?? label} value={query} placeholder={searchLabel}
              onChange={(event) => { setQuery(event.target.value); setActive(0); }} onKeyDown={onKeyDown}
              className="min-w-0 flex-1 bg-transparent text-[13.5px] text-t1 outline-none placeholder:text-t3" />
          </div>
        )}
        {/* the keyboard stays on the trigger when there is no search box: the list handles arrows itself */}
        <ul id={listId} role="listbox" aria-label={label} tabIndex={search ? -1 : 0} onKeyDown={onKeyDown} ref={(node) => { if (node && !search && open) node.focus({ preventScroll: true }); }}
          className="m-0 max-h-64 list-none overflow-auto p-0 outline-none">
          {shown.length === 0 && <li className="px-2.5 py-2 text-meta text-t3">{noMatches}</li>}
          {shown.map((option, index) => {
            const selected = option.value === value;
            return (
              <li key={option.value} role="option" aria-selected={selected} aria-disabled={option.locked || undefined}
                onMouseEnter={() => setActive(index)} onClick={() => choose(option)}
                className={cn(
                  "flex cursor-pointer items-center px-2.5 text-[13.5px] ar:text-[14px] text-t1",
                  rich ? "h-[34px] gap-2.5 rounded-[7px]" : "min-h-8 gap-2 rounded-[6px] py-1",
                  index === active && (rich ? "bg-blue-tint" : "bg-soft"),
                  option.locked && "cursor-not-allowed bg-soft opacity-55",
                )}>
                <span className={cn("whitespace-nowrap", selected ? "font-medium" : "font-normal")}>{option.label}</span>
                {option.meta && <span dir="ltr" className="whitespace-nowrap font-mono text-[11.5px] font-normal tabular-nums text-t3 [unicode-bidi:isolate]">{option.meta}</span>}
                {option.locked && option.lockedReason && <span className="text-[11.5px] text-t3">{option.lockedReason}</span>}
                <span className="ms-auto flex items-center gap-2">
                  {option.isDefault && defaultLabel && <StatusBadge tone="blue">{defaultLabel}</StatusBadge>}
                  {option.locked ? <Lock aria-hidden="true" className="size-[13px] shrink-0 text-t3" strokeWidth={1.75} />
                    : selected ? <Check aria-hidden="true" className="size-3.5 shrink-0 text-primary-text" strokeWidth={2.2} /> : null}
                </span>
              </li>
            );
          })}
        </ul>
        {footer && <div className="mt-1 border-t border-line px-2.5 pb-[5px] pt-[9px] text-[12.5px] font-medium">{footer}</div>}
    </>
  );
  const trigger = (
        <Button
          variant="bare"
          size="bare"
          id={id}
          type="button"
          role="combobox"
          aria-label={label}
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          aria-haspopup="listbox"
          aria-invalid={invalid || undefined}
          aria-describedby={describedBy}
          disabled={disabled}
          onKeyDown={(event) => { if (!open && (event.key === "ArrowDown" || event.key === "ArrowUp")) { event.preventDefault(); setOpen(true); } }}
          className={cn(
            "flex h-8 w-full justify-start gap-2 rounded-md border bg-surface px-2.5 text-start text-[13.5px]! ar:text-[14px]! font-normal text-t1 hover:bg-surface focus-visible:border-primary focus-visible:shadow-field-focus focus-visible:ring-0 focus-visible:ring-offset-0 aria-expanded:border-primary aria-expanded:shadow-field-focus disabled:cursor-not-allowed disabled:opacity-50",
            invalid ? "border-bad" : "border-line-panel",
            className,
          )}
        >
          {leading}
          <span className={cn("min-w-0 truncate", !chosen && "text-t3")}>{chosen ? chosen.label : disabled && disabledHint ? disabledHint : placeholder}</span>
          <span className="ms-auto flex items-center gap-2">
            {!plainTrigger && (triggerMeta ?? chosen?.meta) && <span dir="ltr" className="font-mono text-[11.5px] font-normal tabular-nums text-t3 [unicode-bidi:isolate]">{triggerMeta ?? chosen?.meta}</span>}
            {!plainTrigger && chosen?.isDefault && defaultLabel && <StatusBadge tone="blue">{defaultLabel}</StatusBadge>}
            <ChevronDown aria-hidden="true" strokeWidth={1.75} className="size-[15px] shrink-0 text-t3" />
          </span>
        </Button>
  );
  if (inline) {
    return (
      <div>
        {trigger}
        <div className={cn("mt-[7px] rounded-[10px] border border-line-panel bg-surface shadow-float", rich ? "p-[5px]" : "p-1")}>{panel}</div>
      </div>
    );
  }
  return (
    <Popover open={open} onOpenChange={(next) => { setOpen(next); if (next) { setQuery(""); setActive(-1); } }}>
      <PopoverTrigger asChild>
        {trigger}
      </PopoverTrigger>
      <PopoverContent align="start" sideOffset={6} onOpenAutoFocus={(event) => { if (search) { event.preventDefault(); searchRef.current?.focus(); } }}
        className="mt-0 w-(--radix-popover-trigger-width) min-w-56 rounded-[10px] border-line-panel bg-surface p-1 shadow-float">
        {panel}
      </PopoverContent>
    </Popover>
  );
}
