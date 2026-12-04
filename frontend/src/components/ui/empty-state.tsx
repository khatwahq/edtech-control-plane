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
    <div className="flex flex-col items-center justify-center rounded-lg border border-dashed bg-white px-6 py-16 text-center">
      <Icon aria-hidden="true" className="h-10 w-10 text-muted-foreground" />
      <h2 className="mt-4 text-base font-semibold text-foreground">{title}</h2>
      {description ? <p className={`mt-1 max-w-md text-sm ${error ? "text-red-600" : "text-muted-foreground"}`}>{description}</p> : null}
      {action ? <div className="mt-6">{action}</div> : null}
    </div>
  );
}
