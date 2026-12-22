import type { ReactNode } from "react";

import { BrandMark } from "@/components/brand/BrandMark";
import { useT } from "@/i18n";
import { PRODUCT_LABEL } from "@/lib/brand";

/**
 * The frame of every sign-in page: the CRM's login layout (pages/auth/Login.tsx). A Carbon brand half (white text and white
 * mark, AA on any line of it; the blue is only the decorative rings) with the logo, a welcome line and the decoration, and the form half (title, subtitle, then the form). Before sign-in the language is
 * the browser's; after it, the user's own setting (the user menu).
 */
export function AuthCard({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  const { t } = useT();
  return (
    <main className="flex min-h-screen">
      <div className="hidden md:flex md:w-1/2 bg-carbon text-white p-8 flex-col justify-between relative overflow-hidden">
        <div className="relative z-10 flex items-center justify-between">
          <BrandMark size="lg" light />
        </div>
        <div className="relative z-10 space-y-6 max-w-md">
          <p className="text-4xl font-bold">{t("auth.welcome", { product: PRODUCT_LABEL })}</p>
          <p className="text-white/80 text-lg leading-relaxed">{t("auth.tagline")}</p>
        </div>
        <div className="relative z-10 flex items-center gap-3">
          <p className="text-white/60 text-sm">{t("auth.staffOnly")}</p>
        </div>
        <div aria-hidden="true" className="absolute inset-0 opacity-40">
          <div className="absolute top-20 end-20 w-64 h-64 rounded-full border-8 border-primary/30" />
          <div className="absolute bottom-20 start-20 w-40 h-40 rounded-full border-8 border-primary/30" />
          <div className="absolute top-1/2 start-1/4 w-20 h-20 rounded-full border-4 border-primary/30" />
        </div>
        <BrandMark light showLabel={false} className="pointer-events-none absolute -bottom-6 end-6 opacity-[0.07] [--brand-symbol:16rem]" />
      </div>
      <div className="w-full md:w-1/2 flex items-center justify-center bg-surface p-6 md:p-12">
        <section className="w-full max-w-md space-y-4 [&_input:not([type=checkbox]):not([type=radio])]:h-12">
          <div className="flex justify-between items-center md:hidden mb-8">
            <BrandMark size="lg" showLabel={false} />
          </div>
          <div>
            <h1 className="text-3xl font-semibold text-t1 mb-2">{title}</h1>
            {description ? <p className="text-muted-foreground mb-6">{description}</p> : null}
          </div>
          {children}
        </section>
      </div>
    </main>
  );
}
