import * as DialogPrimitive from "@radix-ui/react-dialog";
import { ChevronDown, Info, Loader2, Unplug, X } from "lucide-react";
import { Fragment, type InputHTMLAttributes, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

import type { AiMoney } from "./khatwaAiApi";
import { amountDigits } from "./format";
import { refusal, useAiText, useAmountText } from "./text";

/** A number, a date or a code: Geist Mono, tabular, left to right. */
export function Mono({ children, className }: { children: ReactNode; className?: string }) {
  return <bdi dir="ltr" className={cn("inline-block whitespace-nowrap font-mono tabular-nums [unicode-bidi:isolate]", className)}>{children}</bdi>;
}

/** An amount as the boards write it: "$400" in English; in Arabic the digits, then the currency's word, smaller, in the sans face. */
export function Amount({ micro, currency, places, suffix = "", className, unitClassName = "text-[11px]", plain }: {
  micro: number | null; currency: string; places?: number;
  /** "/ mo", already translated */
  suffix?: string; className?: string; unitClassName?: string;
  /** the sans face (a KPI) */
  plain?: boolean;
}) {
  const { language } = useAiText();
  const text = useAmountText();
  if (micro === null) return <span className="text-t3">—</span>;
  const face = cn(plain && "font-sans", className);
  if (language !== "ar") return <Mono className={face}>{text(micro, currency, places)}{suffix && ` ${suffix}`}</Mono>;
  return (
    <bdi dir="rtl" className="inline-flex items-baseline gap-[5px] whitespace-nowrap">
      <Mono className={face}>{amountDigits(micro, places)}</Mono>
      <span className={cn("whitespace-nowrap font-sans font-medium", className, "tracking-normal", unitClassName)}>{currency === "USD" ? "دولار" : currency === "EGP" ? "ج.م" : currency}{suffix && ` ${suffix}`}</span>
    </bdi>
  );
}

export function MoneyAmount({ money, ...rest }: { money: AiMoney | null } & Omit<Parameters<typeof Amount>[0], "micro" | "currency">) {
  return <Amount micro={money && money.amount_micro} currency={money?.currency ?? "USD"} {...rest} />;
}

/** The KPI strip: cells between two hairlines, a line between each two. */
export function Kpis({ items }: { items: { label: string; value: ReactNode; sub: ReactNode; tone?: "ok" | "warn" | "bad"; /** a button under the figures */ action?: ReactNode }[] }) {
  return (
    <dl className="m-0 grid grid-cols-1 border-y border-line sm:grid-cols-2 sm:gap-x-7 xl:flex xl:gap-7">
      {items.map((item, index) => (
        <Fragment key={item.label}>
          {index > 0 && <span aria-hidden="true" className="hidden w-px flex-none bg-line xl:block" />}
          <div className="flex min-w-0 flex-1 flex-col items-start gap-1.5 py-3.5">
            <dt className="text-[12.5px] font-medium text-t3">{item.label}</dt>
            <dd className="m-0 whitespace-nowrap text-[26px] font-semibold tabular-nums leading-[1.1] tracking-[-0.03em] text-t1">{item.value}</dd>
            <dd className={cn("m-0 text-[12.5px]", item.tone === "ok" ? "text-ok-text" : item.tone === "warn" ? "text-warn-text" : item.tone === "bad" ? "text-bad" : "text-t3")}>{item.sub}</dd>
            {item.action && <dd className="m-0 mt-1.5">{item.action}</dd>}
          </div>
        </Fragment>
      ))}
    </dl>
  );
}

export function Card({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <div className="flex flex-wrap items-center gap-2.5">
        <h2 className="m-0 text-[14px] font-semibold !leading-[normal] text-t1 ar:text-[14.5px]">{title}</h2>
        {action && <span className="ms-auto inline-flex gap-2">{action}</span>}
      </div>
      {children}
    </section>
  );
}

/**
 * The boards' table: a box with a header line and rounded rows. `cols` is the grid's columns, the same for every row, and
 * `width` the least the columns need to stay readable: in a narrower place the box scrolls sideways. A table without a
 * `width` does not scroll: its rows stack below 720px (their `cols` say how), and its heads are then only read out.
 */
export function Table({ label, cols, width, heads, children }: { label: string; cols: string; width?: string; heads: string[]; children: ReactNode }) {
  return (
    <div className={cn("rounded-xl border border-line", width ? "overflow-x-auto" : "@container")}>
    <div role="table" aria-label={label} className={cn("px-1.5 pb-2 pt-1.5", width)}>
      <div role="row" className={cn("grid gap-x-4 border-b border-line px-4 py-2.5", cols, !width && "@max-[720px]:sr-only")}>
        {heads.map((head, index) => <div key={head || index} role="columnheader" className="text-[12px] font-medium text-t3">{head}</div>)}
      </div>
      <div role="rowgroup" className="flex flex-col gap-0.5 pt-1">{children}</div>
    </div>
    </div>
  );
}

export function Row({ cols, className, children }: { cols: string; className?: string; children: ReactNode }) {
  return <div role="row" className={cn("grid items-center gap-x-4 rounded-lg px-4", cols, className)}>{children}</div>;
}

export function Cell({ className, children }: { className?: string; children?: ReactNode }) {
  return <div role="cell" className={cn("flex min-w-0 items-center", className)}>{children}</div>;
}

export function ClientName({ children, strong }: { children: ReactNode; strong?: boolean }) {
  return <span className={cn("min-w-0 break-words text-[13.5px] text-t1 ar:text-[14px]", strong ? "font-bold" : "font-semibold")}>{children}</span>;
}

/** A grey track with the brand blue over the used part, or a warning colour. */
export function Meter({ percent, height = 5, label, tone }: { percent: number; height?: 5 | 8; label: string; tone?: "warn" | "bad" }) {
  const size = height === 8 ? "h-2 rounded-lg" : "h-[5px] rounded-[5px]";
  const shown = Math.min(100, Math.max(0, percent));
  return (
    <span role="progressbar" aria-label={label} aria-valuenow={shown} aria-valuemin={0} aria-valuemax={100} className={cn("block w-full bg-track", size)}>
      <span className={cn("block", tone === "bad" ? "bg-bad" : tone === "warn" ? "bg-warn-text" : "bg-primary", size)} style={{ width: `${shown}%` }} />
    </span>
  );
}

/** The grey information line under a card. */
export function Note({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-meta leading-[1.65] text-t2">
      <Info aria-hidden="true" strokeWidth={1.75} className="size-[15px] flex-none text-t3" />
      <span>{children}</span>
    </div>
  );
}

export function Quiet({ children }: { children: ReactNode }) {
  return <p className="m-0 px-4 py-4 text-[13px] text-t3">{children}</p>;
}

/** What is shown while a read is under way, or in place of what a failed one would have brought. */
export function ReadState({ error, retry }: { error?: unknown; retry: () => void }) {
  const { tx } = useAiText();
  if (!error) {
    return <div role="status" className="flex items-center gap-2 py-6 text-[12.5px] text-t3"><Loader2 aria-hidden="true" strokeWidth={1.75} className="size-3.5 animate-spin" />{tx("Loading…")}</div>;
  }
  return (
    <div role="alert" className="flex items-center gap-3.5 rounded-lg bg-bad-tint p-4">
      <span className="flex flex-1 flex-col gap-1"><span className="text-[14px] font-semibold text-bad">{tx("We could not load this.")}</span><span className="text-[12.5px] text-t2">{tx(refusal(error))}</span></span>
      <Button size="compact" onClick={retry}>{tx("Try again")}</Button>
    </div>
  );
}

/** A button the person's role may not use stays in its place, disabled, and says why. */
export function ManageButton({ allowed, children, ...props }: { allowed: boolean } & Parameters<typeof Button>[0]) {
  const { tx } = useAiText();
  if (allowed) return <Button size="compact" {...props}>{children}</Button>;
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip content={tx("Not allowed for your role")}><span tabIndex={0} className="inline-flex"><Button size="compact" {...props} disabled>{children}</Button></span></Tooltip>
    </TooltipProvider>
  );
}

const BOX = "flex h-8 items-center gap-2 rounded-md border border-line-panel bg-surface px-2.5 text-[13.5px] text-t1 ar:text-[14px]";

/** The boards' field with its unit at the end ("2,500 min", "300 USD"). */
export function UnitInput({ unit, className, invalid, ...props }: { unit: string; invalid?: boolean } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <span className={cn(BOX, "focus-within:border-primary focus-within:shadow-field-focus", invalid && "border-bad", className)}>
      <input type="text" dir="ltr" aria-invalid={invalid || undefined} {...props}
        className="min-w-0 flex-1 border-0 bg-transparent p-0 font-mono text-[13.5px] text-t1 outline-none rtl:text-end ar:text-[14px]" />
      <span className="text-[12px] text-t3 ar:text-[12.5px]">{unit}</span>
    </span>
  );
}

/** A value that is only shown, in the look of a field (the state of a provider's key). */
export function ShownValue({ children, icon }: { children: ReactNode; icon: ReactNode }) {
  return <div className={cn(BOX, "w-full")}><span>{children}</span><span className="ms-auto inline-flex">{icon}</span></div>;
}

export function Picker({ value, onValueChange, options, label, placeholder }: {
  value: string; onValueChange: (value: string) => void; options: { value: string; label: string }[]; label: string; placeholder?: string;
}) {
  const { dir } = useAiText();
  return (
    <Select dir={dir} value={value} onValueChange={onValueChange}>
      <SelectTrigger aria-label={label} className={cn(BOX, "w-full justify-between py-0 shadow-none [&>svg]:hidden")}>
        <SelectValue placeholder={placeholder} />
        <ChevronDown aria-hidden="true" strokeWidth={1.75} className="ms-auto !block size-3.5 text-t3" />
      </SelectTrigger>
      <SelectContent>{options.map((option) => <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>)}</SelectContent>
    </Select>
  );
}

export function FieldLabel({ children, htmlFor }: { children: ReactNode; htmlFor?: string }) {
  return <label htmlFor={htmlFor} className="text-[12.5px] font-medium text-t2">{children}</label>;
}

/** The centred dialog of the boards: 460 px, radius 14, over a scrim. `mustChoose`: only its own buttons close it, not a click beside it or Escape. */
export function Modal({ open, onClose, title, description, mustChoose = false, children }: { open: boolean; onClose: () => void; title: string; description: string; mustChoose?: boolean; children: ReactNode }) {
  const { tx } = useAiText();
  const hold = (event: Event) => { if (mustChoose) event.preventDefault(); };
  return (
    <DialogPrimitive.Root open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-[var(--scrim)]" />
        <DialogPrimitive.Content onInteractOutside={hold} onEscapeKeyDown={hold} className="fixed start-1/2 top-1/2 z-50 flex w-[460px] max-w-[calc(100vw-32px)] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 rounded-2xl border border-line-panel bg-raised p-[22px] shadow-float outline-none rtl:translate-x-1/2">
          <div className="flex items-start gap-3">
            <div className="flex min-w-0 flex-1 flex-col gap-2">
              <DialogPrimitive.Title className="m-0 text-[18px] font-semibold leading-[1.3] text-t1">{title}</DialogPrimitive.Title>
              <DialogPrimitive.Description className="m-0 text-[13px] leading-[1.6] text-t3">{description}</DialogPrimitive.Description>
            </div>
            {!mustChoose && <DialogPrimitive.Close asChild><Button variant="ghost" size="icon" className="size-6" aria-label={tx("Close")}><X aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button></DialogPrimitive.Close>}
          </div>
          {children}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

export function Problem({ children }: { children?: string | null }) {
  return children ? <p role="alert" className="m-0 text-[12.5px] leading-[1.5] text-bad">{children}</p> : null;
}

/** The panel has no address or admin key for the AI service: every tab says so instead of showing empty lists. */
export function NotConnected() {
  const { tx } = useAiText();
  return (
    <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-line-panel px-5 py-[34px] text-center">
      <span aria-hidden="true" className="flex size-12 items-center justify-center rounded-[14px] bg-track text-t2"><Unplug strokeWidth={1.75} className="size-[22px]" /></span>
      <h2 className="m-0 text-[16px] font-semibold text-t1">{tx("The panel is not connected to the AI service.")}</h2>
      <p className="m-0 max-w-[420px] text-[13px] leading-[1.7] text-t3">{tx("Its address and admin key are set on the panel's server. Nothing here works until then.")}</p>
    </div>
  );
}
