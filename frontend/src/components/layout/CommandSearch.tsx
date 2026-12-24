import { CornerDownLeft, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";

import { Kbd } from "@/components/ds/Kbd";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { useT, type MessageKey } from "@/i18n";
import type { Me } from "@/lib/api/api";
import { cn } from "@/lib/utils";

import { NAV_GROUPS, HOME_ITEM, OVERVIEW_ITEM, visibleNavGroups, type NavItem } from "./navigation";

interface Entry {
  item: Pick<NavItem, "to" | "icon" | "labelKey">;
  group?: MessageKey;
}

/**
 * ⌘K: a search over the panel's pages (the ones this person may open). The global search over clients, leads and
 * servers comes later; this is the keyboard way to any page now. Up and Down move, Enter opens, Escape closes.
 */
export function CommandSearch({ me, open, onOpenChange }: { me: Me; open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useT();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);

  const entries = useMemo<Entry[]>(() => {
    const groups = visibleNavGroups(me, NAV_GROUPS);
    return [
      { item: HOME_ITEM },
      { item: OVERVIEW_ITEM },
      ...groups.flatMap((group) => group.items.map((item) => ({ item, group: group.labelKey }))),
    ];
  }, [me]);
  const text = (entry: Entry) => `${t(entry.item.labelKey)} ${entry.group ? t(entry.group) : ""}`.toLowerCase();
  const needle = query.trim().toLowerCase();
  const results = needle ? entries.filter((entry) => text(entry).includes(needle)) : entries;
  const current = Math.min(active, Math.max(0, results.length - 1));

  function choose(entry: Entry | undefined) {
    if (!entry) return;
    change(false);
    navigate(entry.item.to);
  }

  function change(next: boolean) {
    if (!next) {
      setQuery("");
      setActive(0);
    }
    onOpenChange(next);
  }

  return (
    <Dialog open={open} onOpenChange={change}>
      <DialogContent className="top-[20%] max-w-[520px] translate-y-0 gap-0 overflow-hidden rounded-xl border-line-panel bg-surface p-0 shadow-float sm:rounded-xl">
        <DialogTitle className="sr-only">{t("search.title")}</DialogTitle>
        <DialogDescription className="sr-only">{t("search.description")}</DialogDescription>
        <div className="flex items-center gap-2.5 border-b border-line px-4">
          <Search aria-hidden="true" className="size-4 shrink-0 text-t3" strokeWidth={1.75} />
          <input
            autoFocus
            role="combobox"
            aria-expanded="true"
            aria-controls="command-results"
            aria-activedescendant={results.length ? `command-${current}` : undefined}
            aria-label={t("search.title")}
            value={query}
            placeholder={t("search.placeholder")}
            onChange={(event) => { setQuery(event.target.value); setActive(0); }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") { event.preventDefault(); setActive(Math.min(results.length - 1, current + 1)); }
              else if (event.key === "ArrowUp") { event.preventDefault(); setActive(Math.max(0, current - 1)); }
              else if (event.key === "Enter") { event.preventDefault(); choose(results[current]); }
            }}
            className="h-12 w-full bg-transparent text-row text-t1 outline-none placeholder:text-t3"
          />
        </div>
        <ul id="command-results" role="listbox" aria-label={t("search.results")} className="max-h-[320px] overflow-y-auto p-1.5">
          {results.map((entry, index) => {
            const Icon = entry.item.icon;
            return (
              <li key={`${entry.item.to}-${entry.item.labelKey}`} id={`command-${index}`} role="option" aria-selected={index === current}
                onMouseMove={() => setActive(index)} onClick={() => choose(entry)}
                className={cn("flex h-9 cursor-pointer items-center gap-2.5 rounded-md px-2.5 text-nav", index === current ? "bg-brand-soft text-t1" : "text-t2")}>
                <Icon aria-hidden="true" strokeWidth={1.75} className="size-[15px] shrink-0 text-t3" />
                <span className="truncate font-medium">{t(entry.item.labelKey)}</span>
                {entry.group ? <span className="ms-auto truncate text-meta text-t3">{t(entry.group)}</span> : null}
              </li>
            );
          })}
          {results.length === 0 ? <li role="presentation" className="px-2.5 py-6 text-center text-meta text-t3">{t("search.empty", { query: query.trim() })}</li> : null}
        </ul>
        <div className="flex items-center gap-3 border-t border-line px-4 py-2 text-meta text-t3">
          <span className="flex items-center gap-1.5"><Kbd>↑</Kbd><Kbd>↓</Kbd>{t("search.hintMove")}</span>
          <span className="flex items-center gap-1.5"><Kbd><CornerDownLeft aria-hidden="true" className="size-3" /></Kbd>{t("search.hintOpen")}</span>
          <span className="ms-auto flex items-center gap-1.5"><Kbd>Esc</Kbd>{t("search.hintClose")}</span>
        </div>
      </DialogContent>
    </Dialog>
  );
}
