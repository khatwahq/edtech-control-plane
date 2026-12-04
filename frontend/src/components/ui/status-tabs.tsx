import { cn } from "@/lib/utils";

export interface StatusTab {
  value: string;
  label: string;
  /** From the server; undefined while it loads (no number shown, never a guess). */
  count: number | undefined;
}

/**
 * Status tabs with counts (the reference CRM's list header): one choice, kept by the caller (in the URL). They filter one
 * list rather than switch panels, so they are toggle buttons (aria-pressed) in a labelled group, not an ARIA tablist.
 */
export function StatusTabs({ tabs, value, onChange, label }: { tabs: StatusTab[]; value: string; onChange: (value: string) => void; label: string }) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap items-center gap-1 border-b border-border">
      {tabs.map((tab) => {
        const active = tab.value === value;
        return (
          <button
            key={tab.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(tab.value)}
            className={cn(
              "-mb-px inline-flex items-center gap-2 border-b-2 px-3 py-2 text-label font-medium",
              active ? "border-primary text-primary" : "border-transparent text-ink-muted hover:text-ink",
            )}
          >
            {tab.label}
            <span
              className={cn("min-w-6 rounded-full px-1.5 text-center text-caption tabular-nums",
                active ? "bg-primary text-on-primary" : "bg-surface-soft text-ink-muted-on-soft")}
            >
              {tab.count === undefined ? "…" : tab.count}
            </span>
          </button>
        );
      })}
    </div>
  );
}
