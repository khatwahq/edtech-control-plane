import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

interface EmptyStateProps {
  icon: LucideIcon;
  title: string;
  description?: string;
  action?: ReactNode;
  error?: boolean;
}

/** The one way to say "nothing here yet" or "not allowed": icon, title, a sentence, an optional action. */
export function EmptyState({ icon: Icon, title, description, action, error }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-ui-line-strong bg-ui-card px-6 py-16 text-center">
      <Icon aria-hidden="true" className="size-10 rounded-2xl bg-ui-sunken p-2.5 text-ui-ink-muted" />
      <h2 className="mt-4 font-ui-display text-base font-semibold text-ui-ink">{title}</h2>
      {description ? <p className={`mt-1 max-w-md text-sm ${error ? "text-ui-bad" : "text-ui-ink-muted"}`}>{description}</p> : null}
      {action ? <div className="mt-6">{action}</div> : null}
    </div>
  );
}
