import { Link } from "react-router";

import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { useGetFollowUpRemindersQuery } from "../followUpsApi";

const PAGES = [{ to: "/crm/leads", name: "All leads" }, { to: "/crm/follow-ups", name: "Today · control" }, { to: "/crm/activity", name: "Activity" }] as const;

/** The three pages of the leads: the list, the follow-ups due, and what was done. */
export function LeadTabs({ current }: { current: (typeof PAGES)[number]["to"] }) {
  const tx = useBoardText();
  const due = useGetFollowUpRemindersQuery(undefined).currentData?.attention;
  return (
    <nav aria-label={tx("Leads pages")} className="flex border-b border-line">
      {PAGES.map(({ to, name }) => (
        <Link key={to} to={to} aria-current={to === current ? "page" : undefined}
          className={cn("-mb-px me-[22px] inline-flex h-10 items-center gap-1.5 whitespace-nowrap border-b-2 text-[13.5px]", to === current ? "border-primary font-semibold text-t1" : "border-transparent font-medium text-t3 hover:text-t1")}>
          {tx(name)}{to === "/crm/follow-ups" && due ? <span dir="ltr" className="font-mono text-[11px] text-bad">{due}</span> : null}
        </Link>
      ))}
    </nav>
  );
}
