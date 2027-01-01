import { ArrowLeftRight } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { FX_RATES_PATH } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useCurrencies } from "@/features/catalogs/currencies";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { HINT } from "@/features/settings/parts";
import { useT } from "@/i18n";
import { fieldErrors } from "@/lib/api/errorMessages";
import { cairoToday, formatExactIn, formatMonthIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { CurrencyField } from "./CurrencyField";
import { fxErrorText } from "./codes";
import { DateText } from "./expenses/bits";
import { EmptyBlock, LoadingLine } from "./expenses/states";
import { type FxRate, useCreateFxRateMutation, useGetFxRatesQuery } from "./financeApi";
import { HOME } from "./fx";
import { Head, ListRow, ListTable, PlusMark } from "./page/parts";
import { useFinanceText } from "./text";

const RATE_RE = /^\d+(\.\d+)?$/; // digits and one dot: sent as typed, a string, never turned into a number
const NOTE_MAX = 100;
const MONTHS_BACK = 36;

/** This month and the ones before it, newest first (YYYY-MM): a rate is never entered for a later month. */
function recentMonths(): string[] {
  const [year, month] = cairoToday().split("-").map(Number) as [number, number];
  return Array.from({ length: MONTHS_BACK }, (_, back) => {
    const at = year * 12 + (month - 1) - back;
    return `${Math.floor(at / 12)}-${String((at % 12) + 1).padStart(2, "0")}`;
  });
}

interface Draft {
  month: string;
  from: string;
  to: string;
  value: string;
  note: string;
}

function readDraft(draft: Draft): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!draft.month) errors.month = "Choose the month.";
  if (!draft.from) errors.from = "Choose a currency.";
  if (!draft.to) errors.to = "Choose a currency.";
  if (!errors.from && !errors.to && draft.from.trim() === draft.to.trim()) errors.to = "A rate converts between two different currencies.";
  if (!RATE_RE.test(draft.value.trim())) errors.value = "Write the rate in digits, with at most one dot.";
  return errors;
}

/** A rate as it reads: "1 USD = 48.125 EGP", left to right in both languages. */
function RateText({ from, to, value, className }: { from: string; to: string; value: string; className?: string }) {
  return <span dir="ltr" className={cn("block w-fit max-w-full break-words font-mono text-[13px] tabular-nums", className)}>{`1 ${from} = ${value} ${to}`}</span>;
}

/**
 * Enter a month's rate (finance.manage, step-up finance.fx). It names the rate it replaces (the current one of the
 * month and pair in the list, or none), so a rate someone entered meanwhile is never replaced unseen: the API answers
 * 409 stale_version, and the list is reloaded.
 */
function RateForm({ rates, inUse, onDone }: { rates: FxRate[]; inUse: string[]; onDone: () => void }) {
  const { tx, month: monthName } = useFinanceText();
  const { offered } = useCurrencies();
  const [typed, setDraft] = useState<Omit<Draft, "to"> & { to: string | null }>({ month: "", from: "", to: null, value: "", note: "" });
  const draft: Draft = { ...typed, to: typed.to ?? offered(HOME) };
  // a currency money is already in needs each month's rate, hidden or not
  const used = [...rates.flatMap((rate) => [rate.from_currency, rate.to_currency]), ...inUse];
  const [shown, setShown] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [create, creating] = useCreateFxRateMutation();
  const fields = fieldErrors(error);
  const problem = (mine?: string, server?: string[]) => (mine ? tx(mine) : server?.map((text) => tx(text)).join(" "));
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));
  // a typed rate is between the two currencies it was typed for
  const setSide = (side: "from" | "to", code: string) => set({ [side]: code, ...(draft[side] && draft[side] !== code && { value: "" }) });

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (creating.isLoading) return;
    setError(null);
    const errors = readDraft(draft);
    setShown(errors);
    if (Object.keys(errors).length) return;
    const [month, from, to] = [draft.month, draft.from.trim(), draft.to.trim()];
    const current = rates.find((one) => one.current && one.month === month && one.from_currency === from && one.to_currency === to);
    const result = await create({
      month, from_currency: from, to_currency: to, rate: draft.value.trim(), source_note: draft.note.trim(), replaces: current?.id ?? null,
    });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success(tx("Exchange rate saved."));
    onDone();
  }

  const readable = !Object.keys(readDraft({ ...draft, month: "x" })).length;
  return (
    <form onSubmit={submit} className="grid gap-4">
      <LabeledSelect label={tx("Month")} value={draft.month} onValueChange={(month) => set({ month })} error={problem(shown.month, fields.month)}
        options={[{ value: "", label: tx("Choose a month · control"), disabled: true }, ...recentMonths().map((value) => ({ value, label: monthName(value) }))]} />
      <div className="grid items-start gap-4 sm:grid-cols-2">
        <CurrencyField required={false} label={tx("From currency")} hint={tx("What the cost is in, for example USD.")} error={problem(shown.from, fields.from_currency)}
          value={draft.from} own={used} onChange={(from) => setSide("from", from)} />
        <CurrencyField required={false} label={tx("To currency")} hint={tx("What the client's invoices are in.")} error={problem(shown.to, fields.to_currency)}
          value={draft.to} own={used} onChange={(to) => setSide("to", to)} />
      </div>
      <Field label={tx("Rate · section")} hint={tx("How many of the second currency one of the first buys in that month.")} error={problem(shown.value, fields.rate)}>
        <Input inputMode="decimal" value={draft.value} onChange={(event) => set({ value: event.target.value })} />
      </Field>
      {readable && <RateText from={draft.from.trim()} to={draft.to.trim()} value={draft.value.trim()} className="rounded-lg bg-soft px-3 py-2 text-t1" />}
      <Field label={tx("Where the rate is from (optional)")} error={problem(undefined, fields.source_note)}>
        <Input dir="auto" maxLength={NOTE_MAX} value={draft.note} onChange={(event) => set({ note: event.target.value })} />
      </Field>
      <FormError message={error && !Object.keys(fields).length ? tx(fxErrorText(error)) : null} />
      <DialogFooter>
        <Button type="submit" loading={creating.isLoading}>{tx("Save rate")}</Button>
      </DialogFooter>
    </form>
  );
}

function EnterRate({ rates, inUse }: { rates: FxRate[]; inUse: string[] }) {
  const { tx } = useFinanceText();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" size="compact"><PlusMark />{tx("Enter a rate")}</Button></DialogTrigger>
      {open && (
        <DialogContent size="form" className="max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>{tx("Enter an exchange rate")}</DialogTitle></DialogHeader>
          <DialogDescription>{tx("A rate is never edited. A new one for the same month and currencies takes its place, and the old one stays in the list.")}</DialogDescription>
          <RateForm rates={rates} inUse={inUse} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

const COLS = "max-[760px]:grid-cols-[minmax(0,1fr)_auto] min-[760px]:grid-cols-[96px_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1.3fr)_104px]";
const WIDE = "max-[760px]:hidden";

function RateRow({ rate }: { rate: FxRate }) {
  const { tx } = useFinanceText();
  const { language } = useT();
  const entered = <span className="flex min-w-0 flex-col items-start gap-0.5"><span dir="auto" className="block w-fit max-w-full truncate">{rate.entered_by.name || "—"}</span><DateText className="text-[12px] text-t3">{formatExactIn(rate.entered_at, language)}</DateText></span>;
  const state = rate.current ? <StatusBadge tone="ok" dot>{tx("In use")}</StatusBadge> : <StatusBadge>{tx("Replaced")}</StatusBadge>;
  return (
    <ListRow cols={COLS} tall>
      <span role="cell" className="flex min-w-0 flex-col items-start gap-1 text-[13px] text-t2">
        <DateText className={cn("whitespace-nowrap", rate.current && "font-medium text-t1")}>{formatMonthIn(rate.month, language)}</DateText>
        <span className="flex min-w-0 max-w-full flex-col gap-1 text-[12.5px] min-[760px]:hidden">{rate.source_note && <span dir="auto" className="break-words">{rate.source_note}</span>}{entered}</span>
      </span>
      <span role="cell" className="flex min-w-0 flex-col items-start gap-1.5 max-[760px]:items-end"><RateText from={rate.from_currency} to={rate.to_currency} value={rate.rate} className={rate.current ? "font-medium text-t1" : "text-t3"} /><span className="min-[760px]:hidden">{state}</span></span>
      <span role="cell" className={cn("min-w-0 text-[13px] text-t2", WIDE)}><span dir="auto" className="block w-fit max-w-full break-words">{rate.source_note || "—"}</span></span>
      <span role="cell" className={cn("min-w-0 text-[13px] text-t2", WIDE)}>{entered}</span>
      <span role="cell" className={WIDE}>{state}</span>
    </ListRow>
  );
}

/**
 * The monthly exchange rates (design/finance.md §1.7, §6.3), beside the invoice settings: entered by hand (the panel
 * calls no rate API), used by the revenue dashboard to convert a server cost into the currency of a client's invoices
 * for that month, in that direction only. Read with finance.view or finance.manage; entered with finance.manage only.
 * Every rate stays: the newest of a month and pair is the one in use.
 */
export function FxRatesPage() {
  const { tx } = useFinanceText();
  const canManage = hasPermission(useMe(), "finance.manage");
  const { currentData, error, refetch } = useGetFxRatesQuery();
  const rates = currentData?.results;
  return (
    <SettingsFrame at={FX_RATES_PATH} title={tx("Settings")}>
      <div className="flex flex-wrap items-start gap-3">
        <div className="flex min-w-0 max-w-[720px] flex-1 basis-[260px] flex-col gap-1.5">
          <h2 className="m-0 text-[17px] font-semibold text-t1">{tx("Exchange rates")}</h2>
          <p className={HINT}>{tx("Used when a server's cost and the client's invoices are in different currencies. A month without a rate shows no margin.")}</p>
        </div>
        {canManage && rates && <span className="ms-auto max-[760px]:ms-0"><EnterRate rates={rates} inUse={currentData?.currencies_in_use ?? []} /></span>}
      </div>
      {error && !rates ? <QueryError title={tx("Could not load the exchange rates")} error={error} retry={refetch} />
        : !rates ? <LoadingLine>{tx("Loading")}</LoadingLine>
          : !rates.length ? <EmptyBlock icon={ArrowLeftRight} title={tx("No rates yet")} text={tx("Until a rate is entered, a margin across two currencies stays empty.")} /> : (
            <ListTable label={tx("Exchange rates")} cols={COLS} head={<><Head>{tx("Month")}</Head><Head>{tx("Rate · section")}</Head><Head>{tx("Source · section")}</Head><Head>{tx("Entered by")}</Head><Head>{tx("Status")}</Head></>}>
              {rates.map((rate) => <RateRow key={rate.id} rate={rate} />)}
            </ListTable>
          )}
      {!canManage && <p className={HINT}>{tx("Only someone who may change the finance settings can enter a rate.")}</p>}
    </SettingsFrame>
  );
}
