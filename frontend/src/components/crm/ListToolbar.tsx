import { Search } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { cn } from "@/lib/utils";

export function ListToolbar({ id, value, onSearch, "aria-label": label, placeholder, filter, actions, className = "py-4", controlHeight = "h-10", searchAsYouType }: {
  id?: string;
  value: string;
  onSearch: (value: string) => void;
  "aria-label": string;
  placeholder: string;
  filter: ReactNode;
  actions?: ReactNode;
  /** The wrapper's spacing: the CRM's list toolbar has py-4; inside a filter card it has none. */
  className?: string;
  /** The search field's height: h-10 in a list toolbar, h-12 beside the CRM's filter selects. */
  controlHeight?: "h-10" | "h-12";
  /** Whether this text is searched while typing (default: always). A text it refuses is sent only on Enter or the button. */
  searchAsYouType?: (text: string) => boolean;
}) {
  const [text, setText] = useState(value);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const latestSearch = useRef(onSearch);
  latestSearch.current = onSearch;
  // The search this box last sent. When the URL catches up with it, the box keeps what was typed since: resetting it
  // to that value would drop the keys pressed while the write was rendering ("we" became "w", then "wb").
  const sent = useRef<string | null>(null);
  function send(next: string) {
    sent.current = next;
    latestSearch.current(next);
  }
  useEffect(() => {
    if (value !== sent.current) {
      // A change from elsewhere (a tab, Back, a cleared filter) replaces the box and any search still waiting.
      clearTimeout(timer.current);
      setText(value);
    }
    sent.current = null;
  }, [value]);
  useEffect(() => () => clearTimeout(timer.current), []);

  return (
    <div className={cn("flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between sm:gap-0 sm:space-x-2", className)}>
      <div className="flex flex-wrap gap-2 w-full flex-1 sm:flex-nowrap sm:gap-0 sm:space-x-2">
        <form className="flex max-w-sm w-full" onSubmit={(event) => {
          event.preventDefault();
          clearTimeout(timer.current);
          if (text.trim() !== value) send(text.trim());
        }}>
          <Input id={id} type="search" name="search" aria-label={label} placeholder={placeholder}
            value={text} maxLength={100} onChange={(event) => {
              const next = event.target.value;
              setText(next);
              clearTimeout(timer.current);
              if (next.trim() !== value && (searchAsYouType?.(next) ?? true)) timer.current = setTimeout(() => send(next.trim()), 300);
            }} className={cn("rounded-r-none bg-white", controlHeight)} />
          <Button type="submit" aria-label="Search" className={cn("rounded-l-none", controlHeight)} disabled={text.trim() === value}>
            <Search className="h-4 w-4" />
          </Button>
        </form>
        {filter}
      </div>
      {actions && <div className="flex flex-wrap gap-2 sm:flex-nowrap sm:gap-0 sm:space-x-2">{actions}</div>}
    </div>
  );
}
