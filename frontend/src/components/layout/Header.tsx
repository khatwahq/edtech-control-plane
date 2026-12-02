import type { Me } from "@/lib/api/api";

/** Top bar: who is signed in. Sign-out and the session list arrive with accounts (phase 1, PR 2). */
export function Header({ me }: { me: Me }) {
  return (
    <header className="flex h-14 shrink-0 items-center justify-end gap-3 border-b border-border bg-surface px-6">
      <div className="text-right">
        <div className="text-sm font-medium text-ink">{me.name}</div>
        <div className="text-xs text-ink-muted">{me.email}</div>
      </div>
    </header>
  );
}
