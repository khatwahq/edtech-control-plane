import { type ReactNode, useEffect, useRef } from "react";
import { Link } from "react-router";

import { EXPENSE_CATEGORIES_PATH, FINANCE_SETTINGS_PATH, FX_RATES_PATH, LISTS_PATH, SERVER_LISTS_PATH, SETTINGS_PATH, settingsPages } from "@/components/layout/navigation";
import { useMe } from "@/features/auth/useMe";
import { Soon } from "@/features/finance/expenses/bits";
import { ListsNav } from "@/features/lists/ListsNav";
import type { ListId } from "@/features/lists/lists";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

/** The board's tabs and the pages each one holds, its first page first. A tab with no page yet is "Soon". */
const TABS = [
  { id: "general", label: "General", paths: [SETTINGS_PATH] },
  { id: "team", label: "Team and roles", paths: ["/staff", "/roles", "/server-access"] },
  { id: "lists", label: "Lists · section", paths: [LISTS_PATH, "/packages", SERVER_LISTS_PATH, "/pipeline", EXPENSE_CATEGORIES_PATH] },
  { id: "integrations", label: "Integrations", paths: [] },
  { id: "security", label: "Security", paths: ["/account"] },
  { id: "invoices", label: "Invoices · section", paths: [FINANCE_SETTINGS_PATH, FX_RATES_PATH] },
  { id: "audit", label: "Audit log", paths: ["/audit"] },
] as const;

const TAB = "-mb-px inline-flex h-10 flex-none items-center border-b-2 text-[13.5px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ar:text-[14px]";

/**
 * The frame of a Settings page (Screens 27 to 41): its title, count and button, then the tabs with a page this person
 * may open. `at` is the page shown; a tab that holds several pages lists them under the bar. The page of a list names
 * it (`list`), and shows the lists of its group instead.
 */
export function SettingsFrame({ title, sub, at, list, action, children }: { title: string; sub?: ReactNode; at: string; list?: ListId; action?: ReactNode; children: ReactNode }) {
  const tx = useBoardText();
  const { t, dir } = useT();
  const open = settingsPages(useMe());
  const pagesOf = (paths: readonly string[]) => paths.flatMap((path) => open.filter((page) => page.to === path));
  const tab = TABS.find(({ paths }) => (paths as readonly string[]).includes(at));
  const current = useRef<HTMLAnchorElement>(null);
  // on a phone the later tabs start out of sight. Braces, because Chrome's scrollIntoView returns a promise; once more
  // when the fonts are in, because they change the width of the tabs
  useEffect(() => {
    const show = () => { current.current?.scrollIntoView?.({ block: "nearest", inline: "center" }); };
    show();
    void document.fonts?.ready.then(show);
  }, [tab?.id, dir]);
  const beside = tab?.id === "lists" ? [] : pagesOf(tab?.paths ?? []);
  return (
    <div className="flex min-w-0 flex-col gap-6 [line-height:normal]">
      <div className="flex flex-wrap items-center gap-3.5">
        <h1 className="m-0 text-[28px] font-semibold leading-[1.3] text-t1 en:tracking-[-0.03em] ar:text-[26px]">{title}</h1>
        {sub !== undefined && <span className="min-w-0 text-[14px] text-t3">{sub}</span>}
        {action && <span className="ms-auto">{action}</span>}
      </div>
      <nav aria-label={tx("Settings")} className="flex flex-wrap gap-x-[22px] border-b border-line">
        {TABS.map(({ id, label, paths }) => {
          if (!paths.length) return <Soon key={id}><span aria-disabled="true" className={cn(TAB, "border-transparent font-medium text-t3 opacity-60")}>{tx(label)}</span></Soon>;
          const to = id === "security" ? paths[0] : pagesOf(paths)[0]?.to;
          return to && (
            <Link key={id} ref={id === tab?.id ? current : undefined} to={to} aria-current={id === tab?.id ? "page" : undefined} className={cn(TAB, id === tab?.id ? "border-primary font-semibold text-t1" : "border-transparent font-medium text-t3 hover:text-t1")}>{tx(label)}</Link>
          );
        })}
      </nav>
      {list && <ListsNav list={list} />}
      {beside.length > 1 && (
        <nav aria-label={tab && tx(tab.label)} className="flex flex-wrap gap-x-5 gap-y-2 text-[13px]">
          {beside.map((page) => <Link key={page.to} to={page.to} aria-current={page.to === at ? "page" : undefined} className={page.to === at ? "font-semibold text-t1" : "text-t3 hover:text-t1 hover:underline"}>{t(page.labelKey)}</Link>)}
        </nav>
      )}
      {children}
    </div>
  );
}
