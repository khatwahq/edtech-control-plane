import { Link, useLocation, useSearchParams } from "react-router";

import { Badge } from "@/components/ui/badge";

import { useGetProspectListsQuery, type ListCounts } from "./crmApi";

/** The sub-lists under "Leads" (docs/design/crm.md §12), in the Deal CRM's order; the count is the list's size. */
const SUB_LISTS: { key: keyof ListCounts; label: string; to: string }[] = [
  { key: "all", label: "All", to: "/crm/leads" },
  { key: "fresh", label: "Fresh", to: "/crm/leads?list=fresh" },
  { key: "cold", label: "Cold", to: "/crm/leads?list=cold" },
  { key: "mine", label: "Mine", to: "/crm/leads?list=mine" },
  { key: "rotated", label: "Rotated", to: "/crm/leads?list=rotated" },
  { key: "archived", label: "Archived", to: "/crm/leads?list=archived" },
  { key: "duplicate", label: "Duplicate", to: "/crm/duplicates" },
  { key: "deleted", label: "Deleted", to: "/crm/leads?list=deleted" },
];

/**
 * One counts call feeds every entry. A list the reader may not open has a null count and is left out; the server decides
 * again on every request. A person who works all day moves between these lists, so each is one click (and a Tab stop).
 */
export function LeadSubLists() {
  const counts = useGetProspectListsQuery().currentData;
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  if (!counts) return null;
  const current = params.get("list") || "all";
  return (
    <ul aria-label="Lead lists" className="ml-4 mb-1 space-y-0.5 border-l border-gray-200 pl-2">
      {SUB_LISTS.filter((entry) => counts[entry.key] !== null).map((entry) => {
        const here = entry.key === "duplicate" ? pathname.startsWith("/crm/duplicates") : pathname === "/crm/leads" && current === entry.key;
        const count = counts[entry.key] as number;
        return (
          <li key={entry.key}>
            <Link to={entry.to} aria-current={here ? "page" : undefined} aria-label={`${entry.label}, ${count}`}
              className={`flex items-center justify-between rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                here ? "bg-brand-soft text-primary" : "text-gray-600 hover:bg-gray-50 hover:text-primary"
              }`}>
              <span>{entry.label}</span>
              <Badge variant="secondary" aria-hidden="true" className="px-2">{count}</Badge>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
