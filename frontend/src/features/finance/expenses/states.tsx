import { Loader2, RotateCw, TriangleAlert, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { formatRelativeIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

/** The board's empty and no-result block: a dashed box, a 48 px tile with an icon, a title, a sentence and its buttons. */
export function EmptyBlock({ icon: Icon, title, text, children }: { icon: LucideIcon; title: string; text: string; children?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-line-panel">
      <div className="flex flex-col items-center gap-3 px-5 py-[34px] text-center">
        <span aria-hidden="true" className="flex size-12 items-center justify-center rounded-[14px] bg-track text-t2">
          <Icon strokeWidth={1.75} className="size-[22px]" />
        </span>
        <h2 className="m-0 text-[16px] font-semibold text-t1">{title}</h2>
        <p className="m-0 max-w-[380px] text-[13px] leading-[1.7] text-t3">{text}</p>
        {children && <div className="flex gap-2 pt-1">{children}</div>}
      </div>
    </div>
  );
}

/** A grey bar of the loading state (the page keeps its shape, so nothing jumps). */
export function Bar({ className, style }: { className?: string; style?: React.CSSProperties }) {
  return <span aria-hidden="true" style={style} className={cn("block flex-none rounded-md bg-track", className)} />;
}

export function LoadingLine({ children }: { children: ReactNode }) {
  return (
    <div role="status" className="flex items-center gap-2 text-[12.5px] text-t3">
      <Loader2 aria-hidden="true" strokeWidth={1.75} className="size-3.5 animate-spin text-primary-text" />{children}
    </div>
  );
}

/** The red banner of a failed read: what happened, how old the copy that stays is, and Try again. */
export function ErrorBanner({ title, since, retrying, onRetry, now }: { title: string; since?: string | null; retrying: boolean; onRetry: () => void; now?: string | Date }) {
  const tx = useBoardText();
  const { language } = useT();
  const age = since ? formatRelativeIn(since, now ?? new Date(), language) : null;
  return (
    <div role="alert" className="flex items-start gap-3.5 rounded-[10px] bg-bad-tint p-4">
      <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center rounded-[9px] bg-bad-tint text-bad"><TriangleAlert strokeWidth={1.75} className="size-[18px]" /></span>
      <div className="flex flex-1 flex-col gap-[5px]">
        <span className="text-[14.5px] font-semibold text-bad">{title}</span>
        <span className="text-[12.5px] leading-[1.65] text-t2">{age ? tx("Nothing was lost. This is the list from {when}.").replace("{when}", age) : tx("Nothing was lost. Nothing was shown yet.")}</span>
        {retrying && <span className="text-[12px] text-t3">{tx("Trying again by itself in 10 seconds…")}</span>}
      </div>
      <Button size="compact" onClick={onRetry}><RotateCw aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Try again")}</Button>
    </div>
  );
}
