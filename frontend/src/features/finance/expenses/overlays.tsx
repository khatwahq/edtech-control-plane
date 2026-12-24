import * as DialogPrimitive from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

/**
 * The right-hand drawer of the boards (Add expense, Add vendor): 540 px wide on the end side of the content card, over a
 * scrim that covers the card only (the sidebar stays). It does not move with the page: it is fixed to the window.
 */
export function PanelSheet({ open, onOpenChange, title, description, children, footer }: {
  open: boolean; onOpenChange: (open: boolean) => void; title: string; description: string; children: ReactNode; footer: ReactNode;
}) {
  const { t } = useT();
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-2 z-40 rounded-2xl bg-[var(--scrim)] lg:start-[232px]" />
        <DialogPrimitive.Content aria-describedby={undefined} onOpenAutoFocus={focusFirstField}
          className="fixed bottom-2 end-2 top-2 z-50 flex w-[540px] max-w-[calc(100vw-16px)] flex-col overflow-hidden rounded-e-2xl border-s border-line-panel bg-raised shadow-float outline-none">
          <div className="flex items-center gap-3 border-b border-line px-6 py-5">
            <DialogPrimitive.Title className="m-0 text-[18px] font-semibold leading-[1.3] en:tracking-[-0.02em] text-t1">{title}</DialogPrimitive.Title>
            <span className="sr-only"><DialogPrimitive.Description>{description}</DialogPrimitive.Description></span>
            <DialogPrimitive.Close asChild><Button variant="ghost" size="icon" className="ms-auto size-6 text-t2" aria-label={t("common.close")}><X aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button></DialogPrimitive.Close>
          </div>
          <div className="flex flex-1 flex-col gap-[18px] overflow-y-auto px-6 py-5">{children}</div>
          {footer}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

/** The centred modal of the boards (Reverse this expense?): 500 px, radius 14, a scrim over the whole window. */
export function PanelDialog({ open, onOpenChange, title, description, children, className }: {
  open: boolean; onOpenChange: (open: boolean) => void; title: string; description: string; children: ReactNode; className?: string;
}) {
  const { t } = useT();
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-[var(--scrim)]" />
        <DialogPrimitive.Content aria-describedby={undefined} onOpenAutoFocus={focusFirstField}
          className={cn("fixed start-1/2 top-1/2 z-50 flex w-[500px] max-w-[calc(100vw-32px)] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 rounded-[14px] border border-line-panel bg-raised p-[22px] shadow-float outline-none rtl:translate-x-1/2", className)}>
          <div className="flex items-start gap-3">
            <div className="flex min-w-0 flex-1 flex-col gap-2">
              <DialogPrimitive.Title className="m-0 text-[18px] font-semibold leading-[1.3] en:tracking-[-0.02em] text-t1">{title}</DialogPrimitive.Title>
              <DialogPrimitive.Description className="m-0 text-[13px] leading-[1.6] text-t3">{description}</DialogPrimitive.Description>
            </div>
            <DialogPrimitive.Close asChild><Button variant="ghost" size="icon" className="size-6 text-t2" aria-label={t("common.close")}><X aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button></DialogPrimitive.Close>
          </div>
          {children}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

/** Opening a drawer puts the cursor in its first field, never on the close button. */
function focusFirstField(event: Event) {
  const box = event.currentTarget as HTMLElement | null;
  const field = box?.querySelector<HTMLElement>("input:not([disabled]), button[role=combobox]:not([disabled])");
  if (field) { event.preventDefault(); field.focus(); }
}
