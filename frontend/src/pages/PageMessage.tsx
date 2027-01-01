import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

/** A page that is only a message (not found, something went wrong): the panel's empty state, with the page's heading. */
export function PageMessage({ icon: Icon, title, text, children }: { icon: LucideIcon; title: string; text: string; children: ReactNode }) {
  return (
    <div className="flex min-h-[70vh] items-center justify-center px-5 py-10 [line-height:normal]">
      <div className="flex w-full max-w-[460px] flex-col items-center gap-3 text-center">
        <span aria-hidden="true" className="flex size-12 items-center justify-center rounded-[14px] bg-track text-t2"><Icon strokeWidth={1.75} className="size-[22px]" /></span>
        <h1 className="m-0 text-[22px] font-semibold leading-[1.35] text-t1 en:tracking-[-0.02em]">{title}</h1>
        <p className="m-0 max-w-[380px] text-[13.5px] leading-[1.7] text-t2">{text}</p>
        {children}
      </div>
    </div>
  );
}
