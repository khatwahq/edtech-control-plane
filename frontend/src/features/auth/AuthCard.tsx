import type { ReactNode } from "react";

import { BrandMark } from "@/components/brand/BrandMark";

/** The frame of every sign-in page. */
export function AuthCard({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <main className="grid min-h-screen place-items-center bg-surface-soft p-6">
      <section className="w-full max-w-sm space-y-5 rounded-card border border-border bg-surface p-8 shadow-card">
        <BrandMark size="lg" className="-ms-2.5 -mt-2.5" />
        <div>
          <h1 className="text-h3 font-semibold text-ink">{title}</h1>
          {description ? <p className="mt-1 text-label text-ink-muted">{description}</p> : null}
        </div>
        {children}
      </section>
    </main>
  );
}
