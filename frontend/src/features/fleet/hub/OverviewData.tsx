import type { ReactNode } from "react";
import { ArrowRight, Phone } from "lucide-react";
import { Link } from "react-router";

import { businessReaders, clientFinanceReaders, financeReaders, paymentReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetClientBusinessQuery } from "@/features/business/businessApi";
import {
  type PlanVersion, useGetClientPaymentsQuery, useGetClientPlanQuery,
} from "@/features/finance/financeApi";
import { MODEL_TEXT, formatAxis, rateText } from "@/features/finance/format";
import { formatDayIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useT } from "@/i18n";
import { Mono, Money } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { STEP_LABELS, paidMinor, stepPath, useNextStep } from "./hubData";
import { Stat } from "./parts";

/** The loading value of a KPI: a quiet bar where the number will be. */
const pending = <Skeleton aria-label="…" className="my-0.5 h-6 w-20" />;
const dash = <span className="text-t3">—</span>;

/** An amount in words for a sub line: "EGP 30,000", and in Arabic "30,000 ج.م" like the big amounts. */
function amountLabel(minor: number, currency: string, language: "en" | "ar"): string {
  const text = formatAxis(minor, currency);
  return language === "ar" && currency === "EGP" ? `${text.replace(/^EGP /, "")} ج.م` : text;
}

/** An amount as the board draws it: "EGP 30,000" in English, "30,000 ج.م" in Arabic; any other currency keeps its code. */
function MoneyValue({ minor, currency }: { minor: number; currency: string }) {
  const digits = formatAxis(minor, currency).replace(/^[A-Z]{3} /, "");
  if (currency === "EGP") return <Money amount={digits} num="font-sans" unit="text-[15px] font-medium" />;
  return <Mono className="font-sans">{`${currency} ${digits}`}</Mono>;
}

function useMoneyAccess() {
  const me = useMe();
  return {
    reads: financeReaders.some((key) => hasPermission(me, key)),
    readsPayments: paymentReaders.some((key) => hasPermission(me, key)),
    readsAny: clientFinanceReaders.some((key) => hasPermission(me, key)),
  };
}

/** The contract version in force, which both money KPIs read. Null: none (or not loaded). */
function inForce(results: PlanVersion[] | undefined): PlanVersion | null {
  return results?.find((version) => version.in_force) ?? null;
}

/**
 * Balance («المتبقي»): the in-force contract's upfront (its base fee) less what was paid. Revenue share is its own card next
 * to it (owner decision), so nothing here includes a commission. Hidden without both finance readers.
 */
export function BalanceStat({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const { language } = useT();
  const access = useMoneyAccess();
  const allowed = access.reads && access.readsPayments;
  const plan = useGetClientPlanQuery(clientId, { skip: !allowed });
  const payments = useGetClientPaymentsQuery(clientId, { skip: !allowed });
  if (!allowed) return null;
  const label = tx("Balance");
  const failed = plan.isError ? plan : payments.isError ? payments : undefined;
  if (failed) return <Stat label={label} value={dash} sub={<QueryError compact title={tx("Could not load")} error={failed.error} retry={failed.refetch} />} />;
  if (!plan.currentData || !payments.currentData) return <Stat label={label} value={pending} sub={<Skeleton aria-hidden className="h-3.5 w-24" />} />;
  const version = inForce(plan.currentData.results);
  if (!version) return <Stat label={label} value={dash} sub={tx("No contract in force")} />;
  if (version.base_fee_minor === null) return <Stat label={label} value={dash} sub={tx("No upfront fee")} />;
  const paid = paidMinor(payments.currentData.results, payments.currentData.more, version.currency);
  if (paid === null) return <Stat label={label} value={dash} sub={tx("Not available yet")} />;
  if (paid === "mixed") return <Stat label={label} value={dash} sub={tx("Payments in more than one currency")} />;
  const left = version.base_fee_minor - paid;
  return (
    <Stat label={label} value={<MoneyValue minor={Math.max(0, left)} currency={version.currency} />} tone={left <= 0 ? "ok" : undefined}
      sub={left === 0 ? tx("Paid in full") : left < 0 ? `${tx("Overpaid")} ${amountLabel(-left, version.currency, language)}` : `${tx("Upfront")} ${amountLabel(version.base_fee_minor, version.currency, language)}`} />
  );
}

/** The commission rate of a version as one value: "5 %", "4–7 %" over bands, the monthly fee of a flat model, "—" when hidden or unset. */
function shareValue(version: PlanVersion): ReactNode {
  const terms = version.commission_terms;
  if (!terms) return dash;
  if (terms.model === "flat") return terms.minimum_minor == null ? dash : <MoneyValue minor={terms.minimum_minor} currency={terms.currency || version.currency} />;
  const rates = terms.model === "student_band" ? (terms.bands ?? []).flatMap((band) => (band.rate_bp === null ? [] : [band.rate_bp])) : terms.rate_bp == null ? [] : [terms.rate_bp];
  if (rates.length === 0) return dash;
  const low = Math.min(...rates);
  const high = Math.max(...rates);
  return <Mono className="font-sans">{low === high ? `${rateText(low)}%` : `${rateText(low)}–${rateText(high)}%`}</Mono>;
}

/** Revenue share: the commission terms of the contract in force (model under it; the numbers only with clients.business_metrics, as the API gives them). */
export function RevenueShareStat({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const { reads } = useMoneyAccess();
  const plan = useGetClientPlanQuery(clientId, { skip: !reads });
  if (!reads) return null;
  const label = tx("Revenue share");
  if (plan.isError) return <Stat label={label} value={dash} sub={<QueryError compact title={tx("Could not load")} error={plan.error} retry={plan.refetch} />} />;
  if (!plan.currentData) return <Stat label={label} value={pending} sub={<Skeleton aria-hidden className="h-3.5 w-24" />} />;
  const version = inForce(plan.currentData.results);
  if (!version) return <Stat label={label} value={dash} sub={tx("No contract in force")} />;
  const terms = version.commission_terms;
  if (!terms) return <Stat label={label} value={dash} sub={tx("No commission")} />;
  return <Stat label={label} value={shareValue(version)} sub={tx(MODEL_TEXT[terms.model] ?? terms.model)} />;
}

/** Students: the total from the client's latest business numbers (clients.business_metrics); hidden without it. */
export function StudentsStat({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const allowed = businessReaders.some((key) => hasPermission(me, key));
  const business = useGetClientBusinessQuery(clientId, { skip: !allowed });
  if (!allowed) return null;
  const label = tx("Students");
  if (business.isError) return <Stat label={label} value={dash} sub={<QueryError compact title={tx("Could not load")} error={business.error} retry={business.refetch} />} />;
  if (!business.currentData) return <Stat label={label} value={pending} sub={<Skeleton aria-hidden className="h-3.5 w-24" />} />;
  const latest = business.currentData.latest;
  if (!latest || latest.students_total === null) return <Stat label={label} value={dash} sub={tx("No numbers yet")} />;
  return <Stat label={label} value={<Mono className="font-sans">{String(latest.students_total)}</Mono>} sub={`${tx("as of")} ${formatDayIn(latest.day, language)}`} />;
}

const OPEN_LABEL: Record<string, string> = {
  brand: "Open Brand tab", server: "Open Platform tab", server_setup: "Open Platform tab", server_confirm: "Open Platform tab",
  domain: "Open Platform tab", recovery_key: "Open Platform tab", prepare: "Open Platform tab",
};

/**
 * The board's blue step card: "Step N of M · step", one bar for each go-live check (done, the current one, to do) and a link
 * to where it is done. From the onboarding checks (clients.onboard); hidden without them, with no onboarding row and when
 * every step is done. The board's sentence and "Request brand files" have no data behind them and are not drawn.
 */
export function NextStepBanner({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const me = useMe();
  const { language } = useT();
  const { allowed, checks, next, index, loading, error, refetch } = useNextStep(clientId);
  if (!allowed) return null;
  const readsFinance = clientFinanceReaders.some((key) => hasPermission(me, key));
  const shell = "flex flex-col gap-3 rounded-xl border border-blue-tint-edge bg-blue-tint px-5 py-[18px]";
  if (error) return <section className={shell}><QueryError compact title={tx("Could not load")} error={error} retry={() => void refetch?.()} /></section>;
  if (loading) return <section className={shell} aria-busy="true"><Skeleton aria-hidden className="h-5 w-48" /><Skeleton aria-hidden className="h-1" /></section>;
  if (!checks || !next) return null;
  const done = checks.filter((check, position) => position < index && (check.status === "ok" || check.status === "off"));
  const doneNames = done.slice(-3).map((check) => tx(STEP_LABELS[check.step] ?? check.step));
  const separator = language === "ar" ? "، " : ", ";
  const nextName = tx(STEP_LABELS[next.step] ?? next.step);
  // the sentence says only what the checks say: what the next step is waiting on, and the last few that are done
  const sentence = `${tx(next.status === "blocked" ? "Blocked on · rule" : "Waiting on · rule")} ${nextName}.${doneNames.length ? ` ${doneNames.join(separator)} ${tx("are done · rule")}.` : ""}`;
  const title = `${tx("Step")} ${index + 1} ${tx("of · rule")} ${checks.length} · ${tx(STEP_LABELS[next.step] ?? next.step)}`;
  return (
    <section className={shell}>
      <div className="flex items-center gap-3">
        <span className="text-[14.5px] font-semibold text-t1 ar:text-[15px]">{title}</span>
        <span className="ms-auto flex gap-2">
          {/* no backend sends brand-file requests yet: drawn as the board has it, but disabled and says why */}
          <Button variant="secondary" size="compact" disabled title={tx("Not available yet")} aria-label={`${tx("Request brand files")} · ${tx("Not available yet")}`}>
            <Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Request brand files")}
          </Button>
          <Button variant="secondary" size="compact" asChild>
            <Link to={stepPath(next.step, clientId, readsFinance)}>
              <ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx(OPEN_LABEL[next.step] ?? "Open the step")}
            </Link>
          </Button>
        </span>
      </div>
      <div role="progressbar" aria-label={title} aria-valuemin={0} aria-valuemax={checks.length} aria-valuenow={index + 1} className="flex gap-[3px]">
        {checks.map((check, position) => (
          <span key={`${check.step}-${check.code}`}
            className={cn("h-1 flex-1 rounded-[2px]", position === index ? "bg-primary opacity-[0.55]" : check.status === "ok" || check.status === "off" ? "bg-primary" : "bg-track")} />
        ))}
      </div>
      <div className="text-[13px] leading-[1.6] text-t2 ar:text-[13.5px]">{sentence}</div>
    </section>
  );
}
