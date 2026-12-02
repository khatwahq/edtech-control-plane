import type { ReactNode } from "react";

/** The frame of every sign-in page. */
export function AuthCard({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <main className="grid min-h-screen place-items-center bg-surface-muted p-6">
      <section className="w-full max-w-sm space-y-5 rounded-xl border border-border bg-surface p-8 shadow-sm">
        <div>
          <h1 className="text-lg font-semibold text-ink">{title}</h1>
          {description ? <p className="mt-1 text-sm text-ink-muted">{description}</p> : null}
        </div>
        {children}
      </section>
    </main>
  );
}
