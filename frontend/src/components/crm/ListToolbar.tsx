import { Search } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Button } from "../ui/button";
import { Input } from "../ui/input";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

export function ListToolbar({ id, value, onSearch, "aria-label": label, placeholder, filter, actions, className = "py-4", searchAsYouType }: {
  id?: string;
  value: string;
  onSearch: (value: string) => void;
  "aria-label": string;
  placeholder: string;
  filter: ReactNode;
  actions?: ReactNode;
  /** The wrapper's spacing: the CRM's list toolbar has py-4; inside a filter card it has none. */
  className?: string;
  /** Whether this text is searched while typing (default: always). A text it refuses is sent only on Enter or the button. */
  searchAsYouType?: (text: string) => boolean;
}) {
  const tx = useBoardText();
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
    <div className={cn("flex items-center justify-between space-x-2", className)}>
      <div className="flex space-x-2 w-full flex-1">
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
            }} className="rounded-e-none" />
          <Button type="submit" aria-label={tx("Search")} className="h-8 rounded-s-none" disabled={text.trim() === value}>
            <Search aria-hidden="true" strokeWidth={1.75} className="size-3.5" />
          </Button>
        </form>
        {filter}
      </div>
      {actions && <div className="space-x-2 flex">{actions}</div>}
    </div>
  );
}
