import type { ReactNode } from "react";

/** A date the server sent as YYYY-MM-DD, shown in the reader's locale (as that calendar day, not shifted by time zone). */
export function Day({ value }: { value: string | null }) {
  return value ? <time dateTime={value}>{new Date(`${value}T00:00:00`).toLocaleDateString()}</time> : <>—</>;
}

/** A small status label. */
export function Badge({ tone, children }: { tone: "info" | "success" | "warning" | "error" | "muted"; children: ReactNode }) {
  const styles = {
    info: "bg-info-soft text-info",
    success: "bg-success-soft text-success",
    warning: "bg-warning-soft text-warning",
    error: "bg-error-soft text-error",
    muted: "bg-surface-soft text-ink-muted-on-soft",
  };
  return <span className={`inline-block rounded-control px-2 py-0.5 text-caption ${styles[tone]}`}>{children}</span>;
}
