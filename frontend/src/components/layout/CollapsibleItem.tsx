import { Button } from "@/components/ui/button";
import { ChevronDown, ChevronUp, type LucideIcon } from "lucide-react";
import { Fragment, type ReactNode, useId, useState } from "react";

import { Tooltip } from "@/components/ui/tooltip";

import type { NavGroup } from "./navigation";
import { SidebarItem } from "./SideBarItem";

export function CollapsibleItem({ isOpen, group: { label, items }, icon: Icon, counts, extras }: {
  isOpen: boolean;
  group: NavGroup;
  icon: LucideIcon;
  /** An entry's count by its path (My follow-ups: my due and overdue ones). */
  counts?: Record<string, { value: number; label: string }>;
  /** More to show right under an entry, by its path (Leads: its sub-lists with their counts). Only while the sidebar is open. */
  extras?: Record<string, ReactNode>;
}) {
  const id = useId();
  const [isCollapseOpen, setIsCollapseOpen] = useState(true);
  const toggle = (
    <Button
      type="button"
      variant="ghost"
      aria-label={label}
      aria-expanded={isCollapseOpen}
      aria-controls={`${id}-items`}
      className={`h-auto flex items-center justify-between capitalize cursor-pointer w-full ${
        isOpen ? "gap-3 px-4" : "justify-center px-2"
      } py-3 text-sm font-medium rounded-lg transition-colors text-gray-600 hover:bg-gray-50 hover:text-primary`}
      onClick={() => setIsCollapseOpen(!isCollapseOpen)}
    >
      <span className="flex items-center gap-3">
        <Icon className="h-5 w-5" aria-hidden="true" />
        {isOpen && <span>{label}</span>}
      </span>
      {isCollapseOpen ? <ChevronUp className="h-5 w-5" /> : <ChevronDown className="h-5 w-5" />}
    </Button>
  );
  return (
    <section aria-labelledby={id}>
      <h2 id={id}>
        {isOpen ? toggle : <Tooltip content={label} side="right">{toggle}</Tooltip>}
      </h2>
      <div id={`${id}-items`} hidden={!isCollapseOpen} className="space-y-1 pl-4">
        {items.map((item) => (
          <Fragment key={item.to}>
            <SidebarItem item={item} showLabel={isOpen} subItem count={counts?.[item.to]} />
            {isOpen && extras?.[item.to]}
          </Fragment>
        ))}
      </div>
    </section>
  );
}
