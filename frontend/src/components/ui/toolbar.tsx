import { Filter, Search, X } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { Button } from "./button";
import { Popover, PopoverContent, PopoverTrigger } from "./popover";

/**
 * Search that applies as the person types (after `delay` ms without a key), with a clear button. `value` is the applied
 * search (from the URL); a change made elsewhere (back button, a tab) replaces what is typed.
 */
export function SearchBox({ value, onSearch, label, placeholder, delay = 300 }: {
  value: string;
  onSearch: (value: string) => void;
  label: string;
  placeholder?: string;
  delay?: number;
}) {
  const [text, setText] = useState(value);
  const applied = useRef(value);
  const latest = useRef(onSearch);
  latest.current = onSearch;

  useEffect(() => {
    if (value !== applied.current) {
      applied.current = value;
      setText(value);
    }
  }, [value]);

  useEffect(() => {
    if (text.trim() === applied.current.trim()) return;
    const timer = setTimeout(() => {
      applied.current = text.trim();
      latest.current(text.trim());
    }, delay);
    return () => clearTimeout(timer);
  }, [text, delay]);

  return (
    <div className="relative w-full max-w-xs">
      <Search aria-hidden="true" className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" />
      <input
        type="search"
        name="search"
        aria-label={label}
        placeholder={placeholder}
        value={text}
        maxLength={100}
        onChange={(event) => setText(event.target.value)}
        className="h-10 w-full rounded-control border border-border-input bg-surface ps-9 pe-9 text-label text-ink [&::-webkit-search-cancel-button]:hidden"
      />
      {text && (
        <button type="button" aria-label="Clear search" onClick={() => setText("")}
          className="absolute end-2 top-1/2 -translate-y-1/2 rounded-control p-1 text-ink-muted hover:text-ink">
          <X aria-hidden="true" className="h-4 w-4" />
        </button>
      )}
    </div>
  );
}

/** The Filter button and its popover. `active` = how many filters are set (shown on the button). */
export function FilterPopover({ active, children, onReset }: { active: number; children: ReactNode; onReset: () => void }) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="secondary" aria-label={active ? `Filter, ${active} active` : "Filter"}>
          <Filter aria-hidden="true" className="h-4 w-4" />
          Filter
          {active > 0 && <span className="rounded-full bg-primary px-1.5 text-caption text-on-primary">{active}</span>}
        </Button>
      </PopoverTrigger>
      <PopoverContent aria-label="Filters" className="space-y-4">
        {children}
        <div className="flex justify-end border-t border-border pt-3">
          <Button variant="ghost" size="sm" disabled={!active} onClick={onReset}>Reset filters</Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

/** The page toolbar (the reference CRM's list header): search and filter at the start, actions at the end. */
export function Toolbar({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      {children}
      {actions ? <div className="ms-auto flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}
