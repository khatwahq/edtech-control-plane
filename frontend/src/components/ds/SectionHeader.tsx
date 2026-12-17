import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { Num } from "./Num";

export interface SectionFilter {
  key: string;
  label: string;
  /** A count after the label, in mono. */
  count?: number;
}

/** A list section's header: the title, its count in Geist Mono, text filters at the end (the active one in t1/500) and a 1 px divider. */
export function SectionHeader({ title, count, filters, active, onFilter, className }: {
  title: string;
  count?: number | string;
  filters?: SectionFilter[];
  active?: string;
  onFilter?: (key: string) => void;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-4 pb-2", className)}>
      <h2 className="m-0 text-section font-semibold text-t1">{title}</h2>
      {count !== undefined ? <Num className="text-xs text-t3">{count}</Num> : null}
      {filters?.length ? (
        <div role="group" aria-label={title} className="ms-auto flex flex-wrap gap-x-[18px] gap-y-1 text-section">
          {filters.map((filter) => (
            <Button key={filter.key} type="button" variant="ghost" aria-pressed={filter.key === active} onClick={() => onFilter?.(filter.key)}
              className={cn("h-auto rounded-sm p-0 text-section hover:bg-transparent", filter.key === active ? "font-medium text-t1" : "font-normal text-t3 hover:text-t1")}>
              {filter.label}
              {filter.count !== undefined ? <Num className="text-xs text-t3">{filter.count}</Num> : null}
            </Button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
