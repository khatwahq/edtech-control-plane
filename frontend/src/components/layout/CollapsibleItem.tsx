import { ChevronDown, ChevronUp, type LucideIcon } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Tooltip } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

import type { NavGroup } from "./navigation";
import { SidebarItem } from "./SideBarItem";
import { FOCUS } from "./styles";

export function CollapsibleItem({ isOpen, group: { label, items }, icon: Icon, counts, onNavigate }: {
  isOpen: boolean;
  group: NavGroup;
  icon: LucideIcon;
  /** An entry's count by its path (My follow-ups: my due and overdue ones). */
  counts?: Record<string, { value: number; label: string }>;
  onNavigate?: () => void;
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
      className={cn(
        "flex h-10 w-full cursor-pointer items-center rounded-xl py-0 text-[13px] font-semibold capitalize text-ui-ink-muted",
        "transition-colors hover:bg-ui-sunken hover:text-ui-ink", FOCUS,
        isOpen ? "justify-between gap-3 px-3" : "justify-center px-0",
      )}
      onClick={() => setIsCollapseOpen(!isCollapseOpen)}
    >
      <span className="flex items-center gap-3">
        <Icon className="size-[18px]" aria-hidden="true" />
        {isOpen && <span>{label}</span>}
      </span>
      {isOpen && (isCollapseOpen ? <ChevronUp className="size-4" aria-hidden="true" /> : <ChevronDown className="size-4" aria-hidden="true" />)}
    </Button>
  );
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="m-0 text-base font-normal">
        {isOpen ? toggle : <Tooltip content={label} side="right">{toggle}</Tooltip>}
      </h2>
      <div id={`${id}-items`} hidden={!isCollapseOpen} className={cn("space-y-1", isOpen && "ps-3")}>
        {items.map((item) => <SidebarItem key={item.to} item={item} showLabel={isOpen} subItem count={counts?.[item.to]} onNavigate={onNavigate} />)}
      </div>
    </section>
  );
}
