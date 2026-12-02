import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

interface EmptyStateProps {
  icon: LucideIcon;
  title: string;
  description?: string;
  action?: ReactNode;
}

/** The one way to say "nothing here yet" or "not allowed": icon, title, a sentence, an optional action. */
export function EmptyState({ icon: Icon, title, description, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-card border border-dashed border-border-input px-6 py-16 text-center">
      <Icon aria-hidden="true" className="h-10 w-10 text-ink-muted" />
      <h2 className="mt-4 text-body font-semibold text-ink">{title}</h2>
      {description ? <p className="mt-1 max-w-md text-label text-ink-muted-on-soft">{description}</p> : null}
      {action ? <div className="mt-6">{action}</div> : null}
    </div>
  );
}
