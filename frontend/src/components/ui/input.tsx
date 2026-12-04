import { CircleAlert } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

export function Input({ className, ...props }: ComponentProps<"input">) {
  return (
    <input
      className={cn(
        "h-10 w-full rounded-control border border-border-input bg-surface px-3 text-label text-ink placeholder:text-ink-muted " +
          "hover:border-ink disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block space-y-1.5">
      <span className="text-label font-medium text-ink">{label}</span>
      {children}
      {hint ? <span className="block text-caption text-ink-muted">{hint}</span> : null}
    </label>
  );
}

export function FormError({ message }: { message?: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="flex items-start gap-2 rounded-control bg-error-soft px-3 py-2 text-label text-error">
      <CircleAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{message}</span>
    </p>
  );
}

export function Select({ className, ...props }: ComponentProps<"select">) {
  return (
    <select
      className={cn("h-10 w-full rounded-control border border-border-input bg-surface px-3 text-label text-ink disabled:opacity-50", className)}
      {...props}
    />
  );
}

export function Textarea({ className, ...props }: ComponentProps<"textarea">) {
  return (
    <textarea
      className={cn(
        "min-h-20 w-full rounded-control border border-border-input bg-surface px-3 py-2 text-label text-ink " +
          "placeholder:text-ink-muted hover:border-ink disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}
