import type { ReactNode } from "react";

import { currencyWord } from "@/features/finance/expenses/expenseMath";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { Mono } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { digitsOf, percentOf } from "../words";

/** A number card: its name, the figure and one line under it. */
export function KpiCard({ label, children, sub, tone }: { label: string; children: ReactNode; sub?: ReactNode; tone?: "bad" }) {
  return (
    <div role="group" aria-label={label} className="@container flex min-w-0 flex-col items-start gap-1.5 rounded-xl border border-line px-4 py-3.5">
      <span className="text-[13px] font-medium text-t3">{label}</span>
      <span className={cn("text-[clamp(18px,12cqi,26px)] font-semibold leading-[1.15] tracking-[-0.03em]", tone === "bad" ? "text-bad" : "text-t1")}>{children}</span>
      <div className="min-h-[19px] text-[12px] leading-[1.55] text-t3">{sub}</div>
    </div>
  );
}

/** An amount in a card, large, in the sans face: "38,500 ج.م", "EGP 38,500". */
export function BigMoney({ minor, currency = "EGP" }: { minor: number; currency?: string }) {
  const { language } = useT();
  const digits = <bdi dir="ltr" className="font-sans tabular-nums">{digitsOf(minor, currency)}</bdi>;
  if (language !== "ar") return <span className="whitespace-nowrap">{currency} {digits}</span>;
  return <span className="inline-flex items-baseline gap-[5px] whitespace-nowrap">{digits}<span className="text-[0.92em] tracking-normal">{currencyWord(currency, language)}</span></span>;
}

/** An amount in a row or a table: the number in mono, the currency small beside it. `bare`: the number alone (the card names the currency). */
export function RowMoney({ minor, currency = "EGP", bare, className }: { minor: number; currency?: string; bare?: boolean; className?: string }) {
  const { language } = useT();
  const number = <Mono>{digitsOf(minor, currency)}</Mono>;
  if (bare) return <span className={className}>{number}</span>;
  const unit = <span className="text-[11px]">{currencyWord(currency, language)}</span>;
  return <span className={cn("inline-flex items-baseline gap-[5px] whitespace-nowrap", className)}>{language === "ar" ? <>{number}{unit}</> : <>{unit}{number}</>}</span>;
}

/** "▲ 24% vs November". `up` says whether a rise is good (green), bad (red) or neither. */
export function Change({ bp, against, up = "good" }: { bp: number; against: string; up?: "good" | "bad" | "plain" }) {
  const tx = useBoardText();
  const good = up === "plain" || bp === 0 ? null : (bp > 0) === (up === "good");
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1.5">
      <Mono className={cn("text-[11.5px] font-semibold", good === null ? "text-t2" : good ? "text-ok-text" : "text-bad")}>
        <span aria-hidden="true">{bp > 0 ? "▲ " : bp < 0 ? "▼ " : ""}</span><span className="sr-only">{bp > 0 ? tx("up") : bp < 0 ? tx("down") : ""} </span>{percentOf(Math.abs(bp))}
      </Mono>
      <span>{against}</span>
    </span>
  );
}

/** A percentage that rose or fell: "▲ 9%", "▼ 31%"; no arrow for none. */
export function Growth({ bp }: { bp: number }) {
  const tx = useBoardText();
  return (
    <Mono className={cn("text-[12px] font-semibold", bp > 0 ? "text-ok-text" : bp < 0 ? "text-bad" : "text-t2")}>
      <span aria-hidden="true">{bp > 0 ? "▲ " : bp < 0 ? "▼ " : ""}</span><span className="sr-only">{bp > 0 ? tx("up") : bp < 0 ? tx("down") : ""} </span>{percentOf(Math.abs(bp))}
    </Mono>
  );
}

/** "Not measured" in a table of numbers: a small dashed box, so that it is not read as a value. */
export function NotMeasuredBox() {
  const tx = useBoardText();
  return <span className="inline-flex items-center whitespace-nowrap rounded-md border border-dashed border-line-panel px-1 py-px text-[11.5px] text-t3 en:px-0.5 en:text-[10.5px]">{tx("Not measured")}</span>;
}

/** "—" where there is no number to give: why, on hover and for a screen reader. */
export function Dash({ why }: { why: string }) {
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip content={why}><span tabIndex={0} className="text-t3"><span aria-hidden="true">—</span><span className="sr-only">{why}</span></span></Tooltip>
    </TooltipProvider>
  );
}

/** What nobody measured: in words, never a zero. */
export function NotMeasured() {
  const tx = useBoardText();
  return <span className="text-t3">{tx("Not measured")}</span>;
}

/** A client in a table: cut at its end, never at its start, in either language. */
export function ClientName({ name }: { name: string }) {
  return <span dir="auto" title={name} className="block w-fit max-w-full truncate text-[13.5px] font-medium text-t1">{name}</span>;
}
