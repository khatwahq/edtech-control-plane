import type { ReactNode } from "react";
import { NavLink } from "react-router";

import { ListHeader } from "@/components/layout/PageHeader";
import { useBoardText } from "@/pages/designV2/useBoardText";
import { cn } from "@/lib/utils";

const TABS = [["/inbox", "Messages"], ["/alerts", "Alerts"]] as const;

/** The head of the Inbox (Screens 26 and 39): its title and count, and its two pages, my messages and every alert of the panel. */
export function InboxTop({ title = "Inbox", count, actions }: { title?: "Inbox" | "Alerts"; count?: number; actions?: ReactNode }) {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-6">
      <ListHeader title={tx(title)} count={count} actions={actions} className="flex-wrap" />
      <nav aria-label={tx("Inbox")} className="flex border-b border-line">
        {TABS.map(([to, label]) => (
          <NavLink key={to} to={to} className={({ isActive }) => cn(
            "-mb-px me-[22px] inline-flex h-10 items-center border-b-2 text-[13.5px] ar:text-[14px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            isActive ? "border-primary font-semibold text-t1" : "border-transparent font-medium text-t3 hover:text-t1",
          )}>{tx(label)}</NavLink>
        ))}
      </nav>
    </div>
  );
}
