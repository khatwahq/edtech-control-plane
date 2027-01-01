import type { ReactNode } from "react";

import { BrandMark } from "@/components/brand/BrandMark";

/**
 * The frame of every sign-in page (Screen 30): the wordmark over one card on the panel's ground. Before sign-in the
 * language is the browser's; after it, the user's own setting (the user menu).
 */
export function AuthCard({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <main className="flex min-h-screen flex-col items-center gap-9 bg-canvas px-4 py-10 text-t1 sm:py-14">
      <BrandMark sidebar className="h-[27px]" />
      <section className="flex w-full max-w-[488px] flex-col gap-[18px] rounded-[14px] border border-line-panel bg-surface px-5 py-[26px] shadow-float sm:px-7">
        <div className="flex flex-col gap-1.5">
          <h1 className="m-0 text-[20px] font-semibold leading-[1.4] tracking-[-0.02em] text-t1 ar:tracking-normal">{title}</h1>
          {description ? <p className="m-0 text-[13.5px] leading-[1.65] text-t2 ar:text-[14px]">{description}</p> : null}
        </div>
        {children}
      </section>
    </main>
  );
}
