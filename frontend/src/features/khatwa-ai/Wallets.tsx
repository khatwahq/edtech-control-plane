import { useId, useState } from "react";
import { toast } from "sonner";

import { financeReaders, revenueReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { LabelRow } from "@/components/ui/label";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { CurrenciesUnread } from "@/features/catalogs/CurrenciesUnread";
import { ASK_CURRENCY, useAmountCurrency } from "@/features/catalogs/amountCurrency";
import { useCurrencies } from "@/features/catalogs/currencies";
import { UsualCurrency } from "@/features/catalogs/UsualCurrency";
import { useGetFxRatesQuery } from "@/features/finance/financeApi";
import { parseAmount as parseMoney } from "@/features/finance/format";
import { ManageListLink } from "@/features/lists/ManageListLink";
import { cairoToday, formatClock, formatDayShort, formatInstantDayShort } from "@/lib/datetime";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";

import { dayWords, minutes, parseAmount } from "./format";
import {
  AI_COSTS, AI_MANAGE, type AiAzureTier, type AiPostpaid, type AiProviderId, type AiReconcile, type AiWallet, type AiWalletReason, type AiWallets,
  useGetAiCashQuery, useGetAiVendorsQuery, useReconcileAiWalletMutation, useTopUpAiWalletMutation,
} from "./khatwaAiApi";
import { refusal, useAiText, useAmountText } from "./text";
import { Amount, Card, FieldLabel, Kpis, ManageButton, Meter, Modal, Mono, Picker, Problem, ReadState, UnitInput } from "./ui";

const EXPENSES_MANAGE = "finance.expenses.manage";
const EXPENSE_READERS = ["finance.expenses.view", EXPENSES_MANAGE];
const HOME = "EGP";
const MICRO_PER_MINOR = 10_000; // both USD and EGP have two decimals

const LEVEL: Record<"ok" | "low" | "urgent", { tone: BadgeTone; label: string }> = {
  ok: { tone: "ok", label: "Enough for now" }, low: { tone: "warn", label: "Top up soon" }, urgent: { tone: "bad", label: "Top up now" },
};
const WHY: Record<AiWalletReason, string> = {
  not_set_up: "Record the first top-up, or type the balance the provider shows, and the panel starts counting.",
  reconcile_first: "More was spent than the top-ups recorded here. Match the balance once, and the count is right from then on.",
  reconcile_again: "The AI service started its count again. Match the balance once more.",
  not_reported: "The AI service does not report its spend by provider yet.",
  unavailable: "The AI service does not answer now.",
};

/** "3 days" in each language's own plural. */
function useDays() {
  const { language } = useAiText();
  return (n: number) => {
    if (language !== "ar") return n === 1 ? "1 day" : `${n} days`;
    if (n > 0 && n < 3) return ["يوم واحد", "يومين"][n - 1]!;
    return `${n} ${n % 100 >= 3 && n % 100 <= 10 ? "أيام" : "يوم"}`;
  };
}

const USD = "text-[13px] font-medium text-t1";

function Figure({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="flex min-w-0 flex-col gap-1"><dt className="text-[12px] text-t3 ar:text-[12.5px]">{label}</dt><dd className="m-0 min-w-0 text-[13px] text-t2">{children}</dd></div>;
}

/** The first thing on the tab: what is left at each prepaid provider and how long it lasts, then what the card ones cost. */
export function BalanceStrip({ wallets, names }: { wallets: AiWallets; names: Record<AiProviderId, string> }) {
  const { tx } = useAiText();
  const days = useDays();
  const me = useMe();
  const [adding, setAdding] = useState<AiProviderId | null>(null);
  const added = wallets.providers.find((row): row is AiWallet => row.prepaid && row.id === adding);
  const records = hasPermission(me, AI_MANAGE) && hasPermission(me, EXPENSES_MANAGE);
  const big = (micro: number | null) => <Amount plain micro={micro} currency="USD" className="font-semibold" unitClassName="text-[16.1px] font-medium" />;
  const rows = [...wallets.providers].sort((a, b) => Number(b.prepaid) - Number(a.prepaid));
  return (
    <>
    <Kpis items={rows.map((row) => {
      const tier = row.prepaid ? null : row.azure_tier;
      if (tier?.waiting_count) return { label: tx("{name}: spent this month", { name: names[row.id] }), value: big(row.spend_month_micro), sub: tx("recordings waiting: {n}", { n: tier.waiting_count }), tone: "bad" as const };
      if (!row.prepaid) return { label: tx("{name}: spent this month", { name: names[row.id] }), value: big(row.spend_month_micro), sub: row.azure_tier?.free ? tx("free: {used} of {limit} min", { used: minutes(row.azure_tier.free.used_ms), limit: minutes(row.azure_tier.free.guard_ms) }) : tx("on the card, after use"), tone: row.azure_tier?.free?.waiting || (row.azure_tier?.free?.used_percent ?? 0) >= 100 ? "bad" as const : row.azure_tier?.free?.near ? "warn" as const : undefined };
      const { remaining_micro: left, days_left: n } = row;
      return {
        label: tx("{name}: left", { name: names[row.id] }), value: big(left), tone: row.level ? LEVEL[row.level].tone as "ok" | "warn" | "bad" : undefined,
        sub: left === null ? tx("not known yet") : left <= 0 ? tx("nothing left") : n === null ? tx("no spend this week") : tx("about {days}", { days: n === 0 ? tx("less than a day") : days(n) }),
        action: <ManageButton allowed={records} variant="secondary" aria-label={`${tx("Record a top-up")} · ${names[row.id]}`} onClick={() => setAdding(row.id)}>{tx("Record a top-up")}</ManageButton>,
      };
    })} />
    {added && <TopUpDialog wallet={added} name={names[added.id]} onClose={() => setAdding(null)} />}
    </>
  );
}

/** How much of Azure's free minutes the month has used, and what comes after them. */
function FreeMinutes({ tier, when }: { tier: AiAzureTier; when: (instant: string) => string }) {
  const { tx } = useAiText();
  const { free, waiting_count: waiting, waiting_since: since } = tier;
  const queue = waiting ? <p role="alert" className="m-0 text-[12px] leading-[1.6] text-bad">{tx("Recordings waiting for Azure: {n}.", { n: waiting })}{since && ` ${tx("The oldest has waited since {when}.", { when: when(since) })}`}</p> : null;
  if (!free) return queue;
  const full = free.used_percent >= 100;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
        <span className="text-[12.5px] font-medium text-t2">{tx("Azure free minutes this month")}</span>
        {(free.waiting || full || free.near) && <StatusBadge dot className="h-[22px]" tone={free.waiting || full ? "bad" : "warn"}>{tx(free.waiting ? "Recordings are waiting" : full ? "Used up" : "Almost used up")}</StatusBadge>}
        <span className="ms-auto text-[12.5px] text-t2">{tx("{used} of {limit} min", { used: minutes(free.used_ms), limit: minutes(free.guard_ms) })}</span>
      </div>
      <Meter percent={free.used_percent} tone={full ? "bad" : free.near ? "warn" : undefined} label={tx("Azure free minutes this month")} />
      <p className="m-0 text-[12px] leading-[1.6] text-t3">
        {tx(tier.setting === "F0" ? "After them, recordings wait for the next month's free minutes." : "After them, the paid tier is used.")} {tx("Azure gives {n}; the AI service stops a little earlier to be safe.", { n: minutes(free.cap_ms) })}
      </p>
      {queue}
      {free.error_code && <p role="alert" className="m-0 text-[12px] leading-[1.6] text-bad">{tx(tier.setting === "auto" ? "Azure's free key does not work, so everything goes to the paid tier." : "Azure's free key does not work. Check it on the AI server.")}</p>}
      {free.throttled_24h > 0 && <p className="m-0 text-[12px] leading-[1.6] text-warn-text">{tx("Azure answered “too many requests” in the last 24 hours. Times: {n}.", { n: free.throttled_24h })}</p>}
    </div>
  );
}

/** What is left at a provider and how long it lasts; for one that is paid after use, only what was spent. */
export function WalletBlock({ wallet, wallets, name }: { wallet: AiWallet | AiPostpaid; wallets: AiWallets; name: string }) {
  const { tx, language } = useAiText();
  const days = useDays();
  const me = useMe();
  const [open, setOpen] = useState<"topup" | "reconcile" | null>(null);
  const manages = hasPermission(me, AI_MANAGE);
  const when = (instant: string) => `${dayWords(formatInstantDayShort(instant), language)}، ${formatClock(instant)}`.replace("،", language === "ar" ? "،" : ",");
  const spend = (
    <>
      <Figure label={tx("Spent today")}><Amount micro={wallet.spend_today_micro} currency="USD" className={USD} /></Figure>
      <Figure label={tx("Spent this month")}><Amount micro={wallet.spend_month_micro} currency="USD" className={USD} /></Figure>
    </>
  );
  const stale = wallets.stale && wallets.as_of && <p className="m-0 text-[12px] leading-[1.6] text-warn-text">{tx("The AI service does not answer now. These figures are from {when}.", { when: when(wallets.as_of) })}</p>;
  const grid = "m-0 grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4";

  if (!wallet.prepaid) {
    return (
      <div className="flex flex-col gap-3 border-t border-line pt-3.5">
        <dl className={grid}>{spend}</dl>
        {wallet.azure_tier && <FreeMinutes tier={wallet.azure_tier} when={when} />}
        <p className="m-0 text-[12px] leading-[1.6] text-t3">{tx("Billed on the card after use, so there is no balance to top up.")}</p>
        {stale}
      </div>
    );
  }
  const { remaining_micro: left, last_topup: topUp, last_reconcile: matched, level } = wallet;
  return (
    <div className="flex flex-col gap-3.5 border-t border-line pt-3.5">
      <div className="flex flex-wrap items-end gap-x-4 gap-y-3">
        <div className="flex min-w-0 flex-col gap-1">
          <span className="text-[12.5px] font-medium text-t2">{tx("Balance left")}</span>
          <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
            <Amount plain micro={left} currency="USD" className={cn("text-[22px] font-semibold tracking-[-0.02em]", level === "urgent" ? "text-bad" : "text-t1")} unitClassName="text-[13px]" />
            {level && <StatusBadge dot className="h-[22px]" tone={LEVEL[level].tone}>{tx(LEVEL[level].label)}</StatusBadge>}
          </span>
          {left !== null && <span className="text-[12.5px] text-t3">{left <= 0 ? tx("Nothing is left by our count.") : wallet.days_left === null ? tx("Nothing was spent in the last 7 days.") : wallet.days_left === 0 ? tx("Lasts less than a day at this week's spend.") : tx("Lasts about {days} at this week's spend.", { days: days(wallet.days_left) })}</span>}
        </div>
        <div className="ms-auto flex flex-wrap gap-2">
          <ManageButton allowed={manages} variant="secondary" onClick={() => setOpen("reconcile")}>{tx("Match the balance")}</ManageButton>
          <ManageButton allowed={manages && hasPermission(me, EXPENSES_MANAGE)} onClick={() => setOpen("topup")}>{tx("Record a top-up")}</ManageButton>
        </div>
      </div>
      {left === null && wallet.reason && <p className="m-0 text-[12.5px] leading-[1.6] text-t3">{tx(WHY[wallet.reason])}</p>}
      <dl className={grid}>
        {spend}
        <Figure label={tx("Last top-up")}>{topUp ? <span className="inline-flex flex-wrap items-baseline gap-x-1.5"><Amount micro={topUp.credit_micro} currency="USD" className={USD} /><span className="text-[12px] text-t3">{dayWords(formatDayShort(topUp.paid_on), language)}</span></span> : tx("None yet")}</Figure>
        <Figure label={tx("Balance matched")}>{matched ? dayWords(formatInstantDayShort(matched.recorded_at), language) : tx("Not yet")}</Figure>
      </dl>
      {wallet.provider_balance_micro !== null && wallet.provider_balance_read_at && (
        <p className="m-0 text-[12px] leading-[1.6] text-t3">{tx("{name} itself shows", { name })} <Amount micro={wallet.provider_balance_micro} currency="USD" className="text-[12px] font-medium text-t2" /> · {when(wallet.provider_balance_read_at)}</p>
      )}
      {stale}
      {open === "topup" && <TopUpDialog wallet={wallet} name={name} onClose={() => setOpen(null)} />}
      {open === "reconcile" && <ReconcileDialog wallet={wallet} name={name} onClose={() => setOpen(null)} />}
    </div>
  );
}

/**
 * Money added at a provider. The API records it as an expense of Khatwa AI and as the wallet's line, together, so it is
 * never typed twice. A mistake is taken back by reversing that expense.
 */
function TopUpDialog({ wallet, name, onClose }: { wallet: AiWallet; name: string; onClose: () => void }) {
  const { tx, language } = useAiText();
  const field = useId();
  const me = useMe();
  const vendors = useGetAiVendorsQuery();
  const rates = useGetFxRatesQuery(undefined, { skip: !financeReaders.some((key) => hasPermission(me, key)) });
  const [send, sending] = useTopUpAiWalletMutation();
  const list = vendors.data?.results ?? [];
  const [picked, setPicked] = useState<string | null>(null);
  const [day, setDay] = useState(cairoToday());
  const [amount, setAmount] = useState("");
  const [typedCredit, setTypedCredit] = useState<string | null>(null);
  const [card, setCard] = useState<string | null>(null);
  const [held, setHeld] = useState<"yes" | "no" | "">("");
  const [asks, setAsks] = useState(false);
  const [problem, setProblem] = useState<{ text: string; field?: "amount" | "currency" | "credit" | "rate" } | null>(null);

  const guess = list.find((row) => row.id === wallet.vendor) ?? list.find((row) => row.name.toLowerCase().includes(wallet.id));
  const vendor = list.find((row) => row.id === picked) ?? guess;
  // dollars, as the provider bills, unless the list in Settings hides them and this vendor has nothing in them
  const currencies = useCurrencies(vendor?.currency, ...(vendor?.billed_in ?? []));
  const money = useAmountCurrency({ list: currencies, amount, automatic: currencies.offered("USD") });
  const { currency } = money;
  const foreign = currency !== "" && currency !== HOME;
  const cards = [...new Set(list.map((row) => row.paid_from).filter(Boolean))].sort();
  const paidFrom = card ?? vendor?.paid_from ?? "";
  const known = rates.data?.results.find((row) => row.current && row.month.slice(0, 7) === day.slice(0, 7) && row.from_currency === currency && row.to_currency === HOME)?.rate;
  // the provider may add less than was paid (tax, a card fee), so it can be corrected
  const credit = typedCredit ?? (currency === "USD" ? amount : "");
  const rate = money.rate ?? (known ? String(Number(known)) : "");

  async function submit() {
    if (!vendor) return setProblem({ text: "Choose a vendor." });
    if (day > cairoToday()) return setProblem({ text: "Choose today or a day before it." });
    if (!currency) return setProblem({ text: "Choose a currency.", field: "currency" });
    const paid = parseMoney(amount, currency);
    if (!paid.minor) return setProblem({ text: "Write how much you paid, like 25 or 25.50.", field: "amount" });
    const credited = parseAmount(credit);
    if (!credited) return setProblem({ text: "Write how many dollars the provider added.", field: "credit" });
    const fx = foreign ? rate.trim() : "";
    if (fx && !(/^\d{1,6}(\.\d{1,8})?$/.test(fx) && Number(fx) > 0)) return setProblem({ text: "Write the rate as a number with a dot, like 48.5.", field: "rate" });
    if (asks && !held) return setProblem({ text: "Say whether the matched balance already had this top-up." });
    setProblem(null);
    const result = await send({
      provider: wallet.id, version: wallet.version, paid_on: day, vendor: vendor.id, amount_minor: paid.minor, currency,
      credit_micro: credited, ...(fx ? { fx_rate: fx, fx_currency: HOME } : {}), ...(paidFrom ? { paid_from: paidFrom } : {}),
      ...(asks ? { in_balance: held === "yes" } : {}),
    });
    if (result.error) {
      if ((result.error as Partial<ApiError>).code === "in_balance_required") setAsks(true);
      const named = fieldErrors(result.error);
      return setProblem({ text: refusal(result.error), field: named.currency ? "currency" : named.fx_currency ? "rate" : undefined });
    }
    toast.success(tx("Top-up recorded, and it is in Expenses too."));
    onClose();
  }

  return (
    <Modal open onClose={onClose} title={`${tx("Record a top-up")} · ${name}`} description={tx("It is saved as an expense of Khatwa AI too, so do not add it again in Expenses.")}>
      {!vendors.data ? <ReadState error={vendors.error} retry={() => void vendors.refetch()} /> : list.length === 0 ? <p className="m-0 text-[13px] text-t2">{tx("Add this provider in Finance, Vendors first.")} <ManageListLink list="vendors" /></p> : (
        <>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex min-w-0 flex-col gap-1.5"><LabelRow end={<ManageListLink list="vendors" />}><FieldLabel>{tx("Vendor")}</FieldLabel></LabelRow><Picker label={tx("Vendor")} value={vendor?.id ?? ""} onValueChange={setPicked} placeholder={tx("Choose a vendor")} options={list.map((row) => ({ value: row.id, label: row.name }))} /></div>
            <div className="flex min-w-0 flex-col gap-1.5"><FieldLabel>{tx("Paid on")}</FieldLabel><DatePicker aria-label={tx("Paid on")} value={day} display={(chosen) => dayWords(formatDayShort(chosen), language)} onChange={(next) => { if (next) { setDay(next); setAsks(false); setHeld(""); } }} className="h-8 w-full rounded-md border-line-panel px-2.5 text-[13.5px] shadow-none" /></div>
            <div className="flex min-w-0 flex-col gap-1.5"><FieldLabel htmlFor={`${field}-amount`}>{tx("Amount paid")}</FieldLabel><UnitInput id={`${field}-amount`} autoFocus inputMode="decimal" unit={currency === HOME && language === "ar" ? "ج.م" : currency} value={amount} invalid={problem?.field === "amount"} onChange={(event) => setAmount(event.target.value)} /></div>
            <div className="flex min-w-0 flex-col gap-1.5"><LabelRow end={<ManageListLink list="currencies" />}><FieldLabel>{tx("Currency")}</FieldLabel></LabelRow><Picker label={tx("Currency")} value={currency} onValueChange={(next) => { money.choose(next); setProblem(null); }} placeholder={tx(currencies.loading ? "Loading" : "Choose")} options={currencies.options} />
              {(money.asks || problem?.field === "currency") && <Problem>{tx(money.asks ? ASK_CURRENCY : problem!.text)}</Problem>}<UsualCurrency usual={vendor?.currency} amount={amount} currency={currency} /><CurrenciesUnread from={currencies} /></div>
            <div className="flex min-w-0 flex-col gap-1.5"><FieldLabel htmlFor={`${field}-credit`}>{tx("Dollars the provider added")}</FieldLabel><UnitInput id={`${field}-credit`} inputMode="decimal" unit="USD" value={credit} invalid={problem?.field === "credit"} onChange={(event) => setTypedCredit(event.target.value)} /></div>
            {foreign
              && <div className="flex min-w-0 flex-col gap-1.5"><FieldLabel htmlFor={`${field}-rate`}>{currency === "USD" ? tx("Pounds for one dollar") : tx("Exchange rate ({currency} to EGP)", { currency })}</FieldLabel><UnitInput id={`${field}-rate`} inputMode="decimal" unit={language === "ar" ? "ج.م" : HOME} value={rate} invalid={problem?.field === "rate"} onChange={(event) => money.typeRate(event.target.value)} /></div>}
            {cards.length > 0 && <div className="flex min-w-0 flex-col gap-1.5"><FieldLabel>{tx("Paid from")}</FieldLabel><Picker label={tx("Paid from")} value={paidFrom} onValueChange={setCard} placeholder={tx("Choose")} options={cards.map((label) => ({ value: label, label }))} /></div>}
          </div>
          {foreign && <p className="-mt-1.5 m-0 text-[12px] leading-[1.6] text-t3">{currency === "USD" && <>{tx("If the provider took tax or a fee, write the dollars it really added.")} </>}{tx("Without a rate, this expense is not counted in the pound totals.")}</p>}
          {asks && (
            <fieldset className="m-0 flex flex-col gap-2 rounded-lg border border-line p-3">
              <legend className="px-1 text-[12.5px] font-medium text-t2">{tx("The balance was matched that same day. Did it already have this top-up?")}</legend>
              <SegmentedControl label={tx("Already in the balance")} value={held} onValueChange={(next) => setHeld(next as "yes" | "no")} className="self-start" options={[{ value: "yes", label: tx("Yes, it was in it") }, { value: "no", label: tx("No, it came after") }]} />
            </fieldset>
          )}
        </>
      )}
      <Problem>{problem && problem.field !== "currency" ? tx(problem.text) : null}</Problem>
      <div className="flex justify-end gap-2">
        <Button variant="secondary" size="large" onClick={onClose}>{tx("Cancel")}</Button>
        {list.length > 0 && <Button size="large" loading={sending.isLoading} disabled={money.blocked} onClick={() => void submit()}>{tx("Record a top-up")}</Button>}
      </div>
    </Modal>
  );
}

/** The balance on the provider's own page, typed in: the count starts from it again. */
function ReconcileDialog({ wallet, name, onClose }: { wallet: AiWallet; name: string; onClose: () => void }) {
  const { tx } = useAiText();
  const text = useAmountText();
  const field = useId();
  const [value, setValue] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [send, sending] = useReconcileAiWalletMutation();

  function outcome(saved: AiReconcile): string {
    const gap = saved.difference_micro;
    if (gap === null) return tx("Balance saved. The panel counts from it now.");
    // under a cent is only rounding
    if (Math.abs(gap) < MICRO_PER_MINOR) return tx("Balance saved. It matches our count.");
    return tx(gap < 0 ? "Balance saved. The provider has {n} less than we counted." : "Balance saved. The provider has {n} more than we counted.", { n: text(Math.abs(gap), "USD") });
  }

  async function submit() {
    const balance = parseAmount(value);
    if (balance === null) return setProblem("Write the balance, like 12.40, or 0.");
    setProblem(null);
    const result = await send({ provider: wallet.id, balance_micro: balance, version: wallet.version });
    if (result.error) return setProblem(refusal(result.error));
    toast.success(outcome(result.data));
    onClose();
  }

  return (
    <Modal open onClose={onClose} title={`${tx("Match the balance")} · ${name}`} description={tx("Open the provider's billing page and copy the balance it shows now. The panel counts from it from now on, and keeps the difference on record.")}>
      <form className="flex flex-col gap-4" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
        <div className="flex flex-col gap-1.5">
          <FieldLabel htmlFor={field}>{tx("Balance at the provider")}</FieldLabel>
          <UnitInput id={field} autoFocus inputMode="decimal" unit="USD" value={value} invalid={Boolean(problem)} onChange={(event) => setValue(event.target.value)} />
          {wallet.remaining_micro !== null && <span className="text-[12px] leading-[1.6] text-t3">{tx("Our count now: {n}", { n: text(wallet.remaining_micro, "USD") })}</span>}
        </div>
        <Problem>{problem && tx(problem)}</Problem>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="secondary" size="large" onClick={onClose}>{tx("Cancel")}</Button>
          <Button type="submit" size="large" loading={sending.isLoading}>{tx("Save the balance")}</Button>
        </div>
      </form>
    </Modal>
  );
}

/** This month's cash of Khatwa AI, from Finance's profit and loss: a top-up counts on the day it is paid. */
export function CashCard() {
  const { tx } = useAiText();
  const me = useMe();
  const reads = hasPermission(me, AI_COSTS) && revenueReaders.every((key) => hasPermission(me, key)) && EXPENSE_READERS.some((key) => hasPermission(me, key));
  const cash = useGetAiCashQuery(undefined, { skip: !reads });
  if (!reads) return null;
  if (!cash.data) return <Card title={tx("Khatwa AI money")}><ReadState error={cash.error} retry={() => void cash.refetch()} /></Card>;
  const { currency, total } = cash.data.converted;
  const { revenue_minor: received, expenses_minor: paid, profit_minor: left } = total.services.khatwa_ai;
  const line = (label: string, minor: number, strong?: boolean) => (
    <div className={cn("flex min-h-[38px] items-center gap-3", strong ? "border-t border-line" : "")}>
      <dt className={cn("text-[12.5px] ar:text-[13px]", strong ? "font-semibold text-t1" : "text-t3")}>{label}</dt>
      <dd className="m-0 ms-auto"><Amount micro={minor * MICRO_PER_MINOR} currency={currency} className={cn("text-[13.5px]", strong ? "font-semibold" : "font-medium", strong && minor < 0 ? "text-bad" : "text-t1")} /></dd>
    </div>
  );
  return (
    <Card title={tx("Khatwa AI money")} action={<Mono className="font-sans text-[12px] text-t3">{tx("This month")}</Mono>}>
      <dl className="m-0 flex flex-col">
        {line(tx("Received from clients"), received)}
        {line(tx("Paid out: top-ups and server"), paid)}
        {line(tx("What is left"), left, true)}
      </dl>
      <p className="m-0 text-[12px] leading-[1.6] text-t3">{tx("Cash only: a top-up counts on the day it is paid, not as it is used. The Money tab shows the cost of what was used.")}</p>
      {total.rates_missing && <p className="m-0 text-[12px] leading-[1.6] text-warn-text">{tx("Some amounts have no exchange rate, so they are missing here.")}</p>}
    </Card>
  );
}
