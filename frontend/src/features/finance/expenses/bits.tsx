import { ChevronRight, File, Megaphone, Tag, Users, Wrench, type LucideIcon } from "lucide-react";
import { type ReactNode } from "react";
import { Link } from "react-router";

import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { CloudIcon, FileBoardIcon, GlobeBoardIcon, PlayIcon, RepeatBoardIcon, ServerBoardIcon, SparkleIcon } from "@/components/layout/boardIcons";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type ExpenseCategory, type ExpenseMoney } from "./expensesApi";
import { HOME, amountDigits, currencyWord, initials } from "./expenseMath";
import { categoryName, useFinanceTabs } from "./helpers";


/** What the board draws but nothing backs yet: in its place, disabled, with a short "Soon" tooltip. */
export function Soon({ children, block }: { children: ReactNode; block?: boolean }) {
  const tx = useBoardText();
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip content={tx("Soon")}><span tabIndex={0} className={block ? "flex min-w-0 [&>*]:min-w-0 [&>*]:flex-1" : "inline-flex"}>{children}</span></Tooltip>
    </TooltipProvider>
  );
}

/** A number, an amount or a date: Geist Mono, tabular, left to right (the board's `Num`). */
export function Mono({ children, className }: { children: ReactNode; className?: string }) {
  return <bdi dir="ltr" className={cn("inline-block whitespace-nowrap font-mono tabular-nums [unicode-bidi:isolate]", className)}>{children}</bdi>;
}

/** A date as the board writes it: Mono in English ("24 Dec"); in Arabic words in the sans face, right to left ("24 ديسمبر"). */
export function DateText({ children, className }: { children: string; className?: string }) {
  const { language } = useT();
  if (language !== "ar") return <Mono className={className}>{children}</Mono>;
  return <bdi dir="rtl" className={cn("whitespace-nowrap font-sans tabular-nums", className)}>{children}</bdi>;
}

/** The report's total in pounds; one total per currency while no amount has a rate to pounds; a dash while there is no report. */
export function TotalText({ total, className }: { total: { minor: number; rated: boolean; totals: ExpenseMoney[] } | null; className?: string }) {
  if (!total) return <span className={cn("text-t3", className)}>—</span>;
  if (total.rated) return <Amount minor={total.minor} currency={HOME} className={className} />;
  return <span className="inline-flex flex-wrap gap-x-3">{total.totals.map((money) => <Amount key={money.currency} minor={money.amount_minor} currency={money.currency} className={className} />)}</span>;
}

/** The amount as the board writes it: "USD 40.00" in English, "40.00 دولار" in Arabic (number mono, word in the sans face). */
export function Amount({ minor, currency, className, unitClassName, whole }: { minor: number; currency: string; className?: string; unitClassName?: string; whole?: boolean }) {
  const { language } = useT();
  const digits = amountDigits(minor, currency, whole);
  if (language !== "ar") return <Mono className={className}>{`${currency} ${digits}`}</Mono>;
  return (
    <span className="inline-flex items-baseline gap-[5px] whitespace-nowrap">
      <Mono className={className}>{digits}</Mono>
      <span className={cn("font-sans", unitClassName)}>{currencyWord(currency, language)}</span>
    </span>
  );
}


/** A vendor's round avatar: two letters. */
export function VendorAvatar({ name, size = 26 }: { name: string; size?: 26 | 22 | 44 }) {
  const box = size === 26 ? "size-[26px] text-[11px]" : size === 22 ? "size-[22px] text-[10px]" : "size-11 text-[15px]";
  return <span aria-hidden="true" className={cn("flex flex-none items-center justify-center rounded-full bg-track font-semibold text-t2", box)}>{initials(name)}</span>;
}

const CATEGORY_ICON: Record<string, LucideIcon> = { servers: ServerBoardIcon, video: PlayIcon, ai: SparkleIcon, domains: GlobeBoardIcon, network: CloudIcon, email: FileBoardIcon, tools: Wrench, salaries: Users, marketing: Megaphone, other: File };


/** A pill (20 px, radius 5): a category with its icon, "Monthly", "Reversed". */
export function Pill({ icon: Icon = Tag, children, className }: { icon?: LucideIcon; children: ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex h-5 items-center gap-1.5 whitespace-nowrap rounded-sm border border-badge-edge bg-soft px-[7px] text-[11.5px] font-medium text-t2 ar:text-[12px]", className)}>
      <Icon aria-hidden="true" strokeWidth={1.75} className="size-[11px]" />{children}
    </span>
  );
}

export function CategoryPill({ category, className }: { category: Pick<ExpenseCategory, "slug" | "name" | "name_ar">; className?: string }) {
  const { language } = useT();
  return <Pill icon={(category.slug && CATEGORY_ICON[category.slug]) || Tag} className={className}>{categoryName(category, language)}</Pill>;
}

export function RepeatPill({ cycle }: { cycle: "monthly" | "yearly" }) {
  const tx = useBoardText();
  return <Pill icon={RepeatBoardIcon}>{tx(cycle === "monthly" ? "Monthly" : "Yearly")}</Pill>;
}



const TAB = "-mb-px me-[22px] inline-flex shrink-0 whitespace-nowrap h-[42px] items-center border-b-2 text-[13.5px] ar:text-[14px] ";

/** The Finance tab bar of the board: Contracts, Payments, Invoices, Revenue, Expenses, Vendors, Profit and loss. */
export function FinanceTabs({ current }: { current: "contracts" | "revenue" | "expenses" | "vendors" | "profit" }) {
  const tabs = useFinanceTabs();
  const tx = useBoardText();
  return (
    <nav aria-label={tx("Finance")} className="flex border-b border-line max-[900px]:overflow-x-auto max-[900px]:overflow-y-hidden">
      {tabs.map((tab) => {
        if (!tab.to) {
          return (
            <Soon key={tab.id}>
              <span aria-disabled="true" className={cn(TAB, "cursor-not-allowed border-transparent font-medium text-t3")}>{tab.label}</span>
            </Soon>
          );
        }
        const active = tab.id === current;
        return (
          <Link key={tab.id} to={tab.to} aria-current={active ? "page" : undefined}
            className={cn(TAB, "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", active ? "border-primary font-semibold text-t1" : "border-transparent font-medium text-t3 hover:text-t1")}>
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}

/** The page's head, as the board draws it: breadcrumb, the title with its buttons on the end, then the tab bar. */
export function FinanceHeader({ current, crumbs, title, actions }: {
  current: Parameters<typeof FinanceTabs>[0]["current"];
  crumbs: { label: string; to?: string }[];
  title: ReactNode;
  actions?: ReactNode;
}) {
  const tx = useBoardText();
  return (
    <>
      <div className="flex flex-col gap-4">
        <nav aria-label="breadcrumb" className="flex items-center gap-1.5 text-[12.5px] text-t3">
          <span>{tx("Finance")}</span>
          {crumbs.map((crumb) => (
            <span key={crumb.label} className="flex items-center gap-1.5">
              <ChevronRight aria-hidden="true" strokeWidth={1.75} className="size-[13px] rtl:rotate-180" />
              {crumb.to ? <Link to={crumb.to} className="hover:text-t1">{crumb.label}</Link> : <span className="text-t2">{crumb.label}</span>}
            </span>
          ))}
        </nav>
        <div className="flex flex-wrap items-center gap-3.5">
          <h1 className="m-0 text-[28px] ar:text-[26px] font-semibold leading-[1.3] en:tracking-[-0.03em] text-t1">{title}</h1>
          {actions && <span className="ms-auto flex gap-2">{actions}</span>}
        </div>
      </div>
      <FinanceTabs current={current} />
    </>
  );
}

/** "Visa ·· 4417": the card's name, then the label's own number part in mono (a label never holds a whole number). */
export function PaidFrom({ label }: { label: string }) {
  const match = /^(.*?)\s*(·+\s*\d+)\s*$/.exec(label);
  return (
    <span title={label} className="inline-flex min-w-0 max-w-full items-center gap-[5px]">
      <span dir="auto" className="truncate">{match ? match[1] : label}</span>{match && <Mono className="shrink-0 text-[12px] text-t3">{match[2]}</Mono>}
    </span>
  );
}
