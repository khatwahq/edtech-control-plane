import { Link, useLocation, useSearchParams } from "react-router";

import { Num } from "@/components/ds/Num";
import { useT } from "@/i18n";
import type { MessageKey } from "@/i18n/core";
import { cn } from "@/lib/utils";

import { useGetProspectListsQuery, type ListCounts } from "./crmApi";

/** The sub-lists under "Leads" (docs/design/crm.md §12), in the Deal CRM's order; the count is the list's size. */
const SUB_LISTS: { key: keyof ListCounts; labelKey: MessageKey; to: string }[] = [
  { key: "all", labelKey: "nav.list.all", to: "/crm/leads" },
  { key: "fresh", labelKey: "nav.list.fresh", to: "/crm/leads?list=fresh" },
  { key: "cold", labelKey: "nav.list.cold", to: "/crm/leads?list=cold" },
  { key: "mine", labelKey: "nav.list.mine", to: "/crm/leads?list=mine" },
  { key: "rotated", labelKey: "nav.list.rotated", to: "/crm/leads?list=rotated" },
  { key: "archived", labelKey: "nav.list.archived", to: "/crm/leads?list=archived" },
  { key: "duplicate", labelKey: "nav.list.duplicate", to: "/crm/duplicates" },
  { key: "deleted", labelKey: "nav.list.deleted", to: "/crm/leads?list=deleted" },
];

/**
 * One counts call feeds every entry. A list the reader may not open has a null count and is left out; the server decides
 * again on every request. A person who works all day moves between these lists, so each is one click (and a Tab stop).
 */
export function LeadSubLists({ onNavigate }: { onNavigate?: () => void } = {}) {
  const { t } = useT();
  const counts = useGetProspectListsQuery().currentData;
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  if (!counts) return null;
  const current = params.get("list") || "all";
  return (
    <ul aria-label={t("nav.leadLists")} className="ms-[19px] flex flex-col gap-px border-s border-line ps-2">
      {SUB_LISTS.filter((entry) => counts[entry.key] !== null).map((entry) => {
        const here = entry.key === "duplicate" ? pathname.startsWith("/crm/duplicates") : pathname === "/crm/leads" && current === entry.key;
        const count = counts[entry.key] as number;
        const label = t(entry.labelKey);
        return (
          <li key={entry.key}>
            <Link to={entry.to} onClick={onNavigate} aria-current={here ? "page" : undefined} aria-label={`${label}, ${count}`}
              className={cn("flex h-7 items-center gap-2 rounded-md px-2.5 text-nav font-medium transition-colors",
                here ? "bg-nav-active text-t1" : "text-t2 hover:bg-nav-active/60 hover:text-t1")}>
              <span className="truncate">{label}</span>
              <span aria-hidden="true" className="ms-auto"><Num className="text-[11.5px] text-t3-canvas">{count}</Num></span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * The same lists as a row of chips above the table, for a phone: the sidebar is a drawer there, so without this a
 * person on a phone could not reach Fresh, Cold, Archived or Deleted. It scrolls sideways and is hidden from `lg` up,
 * where the sidebar shows the lists.
 */
export function LeadListChips() {
  const { t } = useT();
  const counts = useGetProspectListsQuery().currentData;
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  if (!counts) return null;
  const current = params.get("list") || "all";
  return (
    <nav aria-label={t("nav.leadListsSmall")} className="-mx-1 mt-4 overflow-x-auto px-1 lg:hidden">
      <ul className="flex w-max gap-2 pb-1">
        {SUB_LISTS.filter((entry) => counts[entry.key] !== null).map((entry) => {
          const here = entry.key === "duplicate" ? pathname.startsWith("/crm/duplicates") : pathname === "/crm/leads" && current === entry.key;
          return (
            <li key={entry.key}>
              <Link to={entry.to} aria-current={here ? "page" : undefined}
                className={`flex h-9 items-center gap-2 whitespace-nowrap rounded-full border px-3 text-sm font-medium ${
                  here ? "border-t1 bg-nav-active text-t1" : "border-line bg-surface text-t2"
                }`}>
                {t(entry.labelKey)} <Num className="text-xs text-t3">{counts[entry.key]}</Num>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
