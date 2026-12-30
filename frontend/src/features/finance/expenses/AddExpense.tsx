import { Check, ChevronDown, Lock, Plus } from "lucide-react";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { CurrenciesUnread } from "@/features/catalogs/CurrenciesUnread";
import { ASK_CURRENCY, useAmountCurrency } from "@/features/catalogs/amountCurrency";
import { useCurrencies } from "@/features/catalogs/currencies";
import { UsualCurrency } from "@/features/catalogs/UsualCurrency";
import { ManageListLink } from "@/features/lists/ManageListLink";
import { Button } from "@/components/ui/button";
import { DatePicker } from "@/components/ui/date-picker";
import { Popover, PopoverAnchor, PopoverContent } from "@/components/ui/popover";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Switch } from "@/components/ui/switch";
import { financeReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetFxRatesQuery } from "@/features/finance/financeApi";
import { parseAmount } from "@/features/finance/format";
import { rateString, worthInEgp } from "@/features/finance/fx";
import { useT } from "@/i18n";
import { cairoToday, formatDayIn, formatDayShortIn, formatMonthNameIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { Amount, Mono, Soon, VendorAvatar } from "./bits";
import { fieldErrors } from "@/lib/api/errorMessages";

import { expenseErrorKey } from "./codes";
import { HOME, amountDigits, currencyWord } from "./expenseMath";
import { type ExpenseInput, type Service, SERVICES, type Vendor, useAddReceiptMutation, useCreateVendorMutation, useGetExpenseCategoriesQuery, useGetVendorsQuery, useRecordExpenseMutation } from "./expensesApi";
import { FIELD, V2Field, V2Input, V2Select } from "./fields";
import { PanelSheet } from "./overlays";
import { ChosenReceipt, ReceiptDrop } from "./receipts";
import { useClientOptions } from "./useExpenseData";
import { categoryName, serviceName } from "./helpers";
import { EXPENSES_PATH } from "./paths";

const NEW_CARD = "__new__";

function VendorPicker({ vendors, value, onPick, onCreate, canCreate, invalid, error }: {
  vendors: Vendor[]; value: Vendor | null; onPick: (vendor: Vendor) => void; onCreate: (name: string) => Promise<void>; canCreate: boolean; invalid: boolean; error: string | null;
}) {
  const tx = useBoardText();
  const { language } = useT();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const field = useRef<HTMLDivElement>(null);
  const typed = query.trim();
  const matches = typed ? vendors.filter((vendor) => vendor.name.toLowerCase().includes(typed.toLowerCase())) : vendors;
  const exact = vendors.some((vendor) => vendor.name.toLowerCase() === typed.toLowerCase());
  return (
    <V2Field label={tx("Vendor")} required manage={<ManageListLink list="vendors" />} error={error} htmlFor="expense-vendor">
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverAnchor asChild>
          <div ref={field} className={cn(FIELD, open && "border-primary shadow-field-focus", invalid && "border-bad")}>
            {value && !open && <VendorAvatar name={value.name} size={22} />}
            <input id="expense-vendor" role="combobox" aria-expanded={open} aria-controls="expense-vendors" aria-autocomplete="list"
              className="min-w-0 flex-1 border-0 bg-transparent p-0 text-[13.5px] text-t1 outline-none placeholder:text-t3"
              placeholder={tx("Choose a vendor")} value={open ? query : value?.name ?? ""}
              onFocus={() => { setQuery(""); setOpen(true); }} onClick={() => setOpen(true)} onChange={(event) => { setQuery(event.target.value); setOpen(true); }}
              onKeyDown={(event) => { if (event.key === "Enter" && matches[0] && !(canCreate && typed && !exact && !matches.length)) { event.preventDefault(); onPick(matches[0]); setOpen(false); } }} />
            <ChevronDown aria-hidden="true" strokeWidth={1.75} className="size-3.5 flex-none text-t3" />
          </div>
        </PopoverAnchor>
        <PopoverContent align="start" onOpenAutoFocus={(event) => event.preventDefault()}
          // the field itself is part of the list: a click or the focus on it is not "outside", which would close the list again
          onInteractOutside={(event) => { if (field.current?.contains(event.target as Node)) event.preventDefault(); }}
          className="w-[var(--radix-popover-trigger-width)] rounded-xl border-line-panel bg-raised p-1.5 shadow-float">
          <ul id="expense-vendors" role="listbox" aria-label={tx("Vendor")} className="m-0 flex max-h-64 list-none flex-col gap-px overflow-y-auto p-0">
            {matches.map((vendor) => (
              <li key={vendor.id} role="option" aria-selected={vendor.id === value?.id}>
                <Button variant="bare" size="bare" type="button" onClick={() => { onPick(vendor); setOpen(false); }}
                  className={cn("flex h-8 w-full items-center gap-2 rounded-md px-2.5 text-start text-[13.5px] text-t1 hover:bg-soft", vendor.id === value?.id && "bg-blue-tint")}>
                  <span dir="auto" title={vendor.name} className="truncate">{vendor.name}</span>
                  <span className="ms-auto flex items-center gap-2 text-[12.5px] text-t3">{vendor.category ? categoryName(vendor.category, language) : ""}{vendor.id === value?.id && <Check aria-hidden="true" strokeWidth={2} className="size-3.5 text-primary-text" />}</span>
                </Button>
              </li>
            ))}
            {!matches.length && !(canCreate && typed) && <li className="px-2.5 py-2 text-[12.5px] text-t3">{tx("No vendor matches")}</li>}
          </ul>
          {canCreate && typed && !exact && (
            <div className="mt-1 border-t border-line pt-1">
              <Button variant="bare" size="bare" type="button" disabled={busy} onClick={async () => { setBusy(true); await onCreate(typed); setBusy(false); setOpen(false); }}
                className="flex h-8 w-full items-center gap-2 rounded-md px-2.5 text-start text-[13.5px] font-medium text-primary-text hover:bg-soft disabled:opacity-55">
                <Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add “{name}” as a new vendor").replace("{name}", typed)}
              </Button>
            </div>
          )}
        </PopoverContent>
      </Popover>
    </V2Field>
  );
}

/**
 * Add expense (the board's drawer). A vendor fills the category, the currency and the card; a foreign amount takes the
 * month's rate when one was entered (Finance, Exchange rates) and shows the pounds; a cost can be counted on the whole
 * company, a service or a client. Saving needs finance.expenses.manage and a fresh step-up; a saved expense is never edited.
 */
export function AddExpenseSheet({ open, onOpenChange, vendorId }: { open: boolean; onOpenChange: (open: boolean) => void; vendorId?: string }) {
  const tx = useBoardText();
  const { language } = useT();
  const navigate = useNavigate();
  const me = useMe();
  const vendors = useGetVendorsQuery({ active: true });
  const categories = useGetExpenseCategoriesQuery({ active: true });
  const rates = useGetFxRatesQuery(undefined, { skip: !financeReaders.some((key) => hasPermission(me, key)) });
  const { clients, allowed: readsClients } = useClientOptions();
  const [record, saving] = useRecordExpenseMutation();
  const [createVendor] = useCreateVendorMutation();

  const [pickedVendor, setVendor] = useState<Vendor | null>(null);
  const vendor = vendors.currentData?.results.find((row) => row.id === pickedVendor?.id) ?? pickedVendor;
  const [spentOn, setSpentOn] = useState(cairoToday());
  const [categoryId, setCategoryId] = useState("");
  const [amount, setAmount] = useState("");
  const rateNote = useId();
  // a hidden currency only for a vendor whose own it is, or that was billed in it (expenses/services.py billed_in)
  const currencies = useCurrencies(vendor?.currency, ...(vendor?.billed_in ?? []));
  const money = useAmountCurrency({ list: currencies, amount, automatic: vendor?.currency ? currencies.offered(vendor.currency) : currencies.preselect });
  const { currency } = money;
  const foreign = currency !== "" && currency !== HOME;
  const [mode, setMode] = useState<"company" | "service" | "client">("company");
  const [clientId, setClientId] = useState("");
  const [service, setService] = useState<string>("");
  const [paidFrom, setPaidFrom] = useState("");
  const [newCard, setNewCard] = useState(false);
  const [repeats, setRepeats] = useState(false);
  const [cycle, setCycle] = useState<"monthly" | "yearly">("monthly");
  const [note, setNote] = useState("");
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<File | null>(null);
  const [receiptProblem, setReceiptProblem] = useState<string | null>(null);
  const [addReceipt, attaching] = useAddReceiptMutation();

  const list = useMemo(() => vendors.currentData?.results ?? [], [vendors.currentData]);
  const picked = useRef(false);
  function pick(next: Vendor) {
    fillFrom(next);
    if (next.currency) money.refill();
  }
  function fillFrom(next: Vendor) {
    setVendor(next);
    if (next.category) setCategoryId(next.category.id);
    if (next.paid_from) { setPaidFrom(next.paid_from); setNewCard(false); }
    setProblems((current) => ({ ...current, vendor: "" }));
  }
  useEffect(() => {
    if (picked.current || !vendorId || !list.length) return;
    const match = list.find((row) => row.id === vendorId);
    if (match) { picked.current = true; fillFrom(match); }
  }, [vendorId, list]);

  const monthKey = spentOn.slice(0, 7);
  const automatic = useMemo(() => {
    if (!foreign) return null;
    const found = (rates.currentData?.results ?? []).find((row) => row.current && row.month.slice(0, 7) === monthKey && row.from_currency === currency && row.to_currency === HOME);
    return found?.rate ?? null;
  }, [rates.currentData, currency, foreign, monthKey]);
  const rateTyped = money.rate !== null;
  const rate = money.rate ?? (automatic ? String(Number(automatic)).replace(/^(\d+)$/, "$1.00") : "");

  const parsed = parseAmount(amount, currency);
  const rateValue = foreign ? rateString(rate) : null;
  const pounds = parsed.minor && rateValue ? worthInEgp(parsed.minor, currency, rateValue) : null;
  const paidOptions = [...new Set([...list.map((row) => row.paid_from), paidFrom].filter(Boolean))].sort();

  function validate(): Record<string, string> {
    const found: Record<string, string> = {};
    if (!vendor) found.vendor = "Choose a vendor.";
    if (!categoryId) found.category = "Choose a category.";
    if (!parsed.minor) found.amount = parsed.error ? parsed.error : "Write how much you paid.";
    if (!currency) found.currency = "Choose a currency.";
    if (!paidFrom.trim()) found.paidFrom = "Choose where the money came from.";
    if (mode === "client" && !clientId) found.client = "Choose a client.";
    if (mode === "service" && !service) found.service = "Choose a service.";
    if (foreign && rate.trim() && !rateValue) found.rate = rate.includes(",") ? "Write the rate with a dot before any decimals, like 48.5, and no commas." : "Write the exchange rate as a number above zero.";
    return found;
  }

  async function submit() {
    const found = validate();
    setProblems(found);
    setFailure(null);
    if (Object.keys(found).length) return;
    const lines: ExpenseInput["allocations"] = mode === "company" ? [] : [{ client: mode === "client" ? clientId : null, service: (service || "") as Service | "", amount_minor: parsed.minor! }];
    const body: ExpenseInput = {
      spent_on: spentOn, vendor: vendor!.id, category: categoryId, amount_minor: parsed.minor!, currency, paid_from: paidFrom.trim(), note: note.trim(),
      recurring: repeats, ...(repeats ? { cycle } : {}), allocations: lines,
      ...(rateValue ? { fx_rate: rateValue, fx_currency: HOME } : {}),
    };
    const result = await record(body);
    if ("error" in result) {
      const words = expenseErrorKey(result.error);
      const named = fieldErrors(result.error);
      if (named.currency) setProblems({ currency: words });
      else if (named.fx_currency) setProblems({ rate: words });
      else setFailure(tx(words));
      return;
    }
    const saved = result.data;
    // the expense is recorded now whatever happens to the file: saving again would record it twice
    const attached = receipt ? await addReceipt({ id: saved.id, file: receipt }) : null;
    const refused = attached && "error" in attached ? tx(expenseErrorKey(attached.error)) : null;
    if (refused !== null) {
      toast.warning(tx("The expense is saved, but the receipt is not attached"), {
        duration: 15_000,
        description: `${refused} ${tx("Attach it from the expense's own page.")}`,
        action: { label: tx("View · section"), onClick: () => navigate(`${EXPENSES_PATH}/${saved.id}`) },
      });
      onOpenChange(false);
      return;
    }
    toast.success(tx("Expense saved"), {
      description: `${vendor!.name}, ${amountDigits(pounds ?? parsed.minor!, pounds ? HOME : currency)} ${currencyWord(pounds ? HOME : currency, language)}. ${tx("Counted in {month}.").replace("{month}", formatMonthNameIn(spentOn.slice(0, 7), language))}`,
      action: { label: tx("View · section"), onClick: () => navigate(`${EXPENSES_PATH}/${saved.id}`) },
    });
    onOpenChange(false);
  }

  const errors = problems;
  // the reminder follows the vendor's due date, never "It repeats"
  const nextDue = vendor?.cycle_starts && spentOn >= vendor.cycle_starts ? vendor.following_due : vendor?.next_due;
  return (
    <PanelSheet open={open} onOpenChange={onOpenChange} title={tx("Add expense")} description={tx("Record money the company paid. A saved expense cannot be edited.")}
      footer={(
        <div className="flex flex-col gap-3.5 border-t border-line px-6 py-4">
          {failure && <p role="alert" className="m-0 text-[12.5px] leading-[1.5] text-bad">{failure}</p>}
          <p className="m-0 flex items-start gap-2.5 text-[12.5px] leading-[1.6] text-t2"><Lock aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3 flex-none text-t3" />{tx("After you save, this expense cannot be edited. If something is wrong, you reverse it and add a new one.")}</p>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="large" onClick={() => onOpenChange(false)}>{tx("Cancel")}</Button>
            <Button size="large" loading={saving.isLoading || attaching.isLoading} disabled={money.blocked} onClick={() => void submit()}>{tx("Save expense")}</Button>
          </div>
        </div>
      )}>
      <VendorPicker vendors={list} value={vendor} onPick={pick} canCreate invalid={Boolean(errors.vendor)} error={errors.vendor ? tx(errors.vendor) : null}
        onCreate={async (name) => {
          const result = await createVendor({ name });
          if ("error" in result) setFailure(tx(expenseErrorKey(result.error)));
          else pick(result.data);
        }} />
      {vendor && !money.asks && (!vendor.currency || vendor.currency === currency) && <p className="-mt-3 m-0 text-[12.5px] leading-[1.5] text-t3">{tx("Category, currency and card were filled from this vendor.")}</p>}

      <div className="grid grid-cols-2 gap-3.5">
        <V2Field label={tx("Date")} required>
          <DatePicker aria-label={tx("Date")} value={spentOn} display={(day) => formatDayIn(day, language)} onChange={(day) => day && setSpentOn(day)} className="h-8 flex-row-reverse justify-between rounded-md border-line-panel px-2.5 text-[13.5px] text-t1 shadow-none [&_svg]:size-3.5 [&_svg]:text-t3" />
        </V2Field>
        <V2Field label={tx("Category")} required manage={<ManageListLink list="categories" />} error={errors.category ? tx(errors.category) : null}>
          <V2Select label={tx("Category")} value={categoryId} onValueChange={setCategoryId} invalid={Boolean(errors.category)} placeholder={tx("Choose")}
            options={(categories.currentData?.results ?? []).map((category) => ({ value: category.id, label: categoryName(category, language) }))} />
        </V2Field>
      </div>

      <div className="grid grid-cols-[2fr_3fr] items-start sm:grid-cols-2 gap-3.5">
        <V2Field label={tx("Amount")} required error={errors.amount ? tx(errors.amount) : null} htmlFor="expense-amount">
          <V2Input id="expense-amount" mono inputMode="decimal" dir="ltr" placeholder="0.00" value={amount} aria-invalid={Boolean(errors.amount) || undefined}
            onChange={(event) => setAmount(event.target.value)} />
        </V2Field>
        <V2Field label={tx("Currency")} required manage={<ManageListLink list="currencies" />} error={money.asks ? tx(ASK_CURRENCY) : errors.currency ? tx(errors.currency) : null}>
          <V2Select label={tx("Currency")} value={currency} onValueChange={(next) => { money.choose(next); setProblems((current) => ({ ...current, currency: "", rate: "" })); }} placeholder={tx(currencies.loading ? "Loading" : "Choose")} invalid={money.asks || Boolean(errors.currency)} options={currencies.options} />
          <UsualCurrency usual={vendor?.currency} amount={amount} currency={currency} />
          <CurrenciesUnread from={currencies} />
        </V2Field>
      </div>

      {foreign && (
        <div className="flex flex-col gap-1.5">
          <span className="text-[12.5px] font-medium text-t2">{tx("Exchange rate on {day}").replace("{day}", formatDayShortIn(spentOn, language))}</span>
          <div className="flex items-center gap-2.5">
            <span className="flex items-center gap-2 text-[13.5px] text-t2">{language === "ar" ? <bdi>{`1 ${currencyWord(currency, language)} =`}</bdi> : <Mono>{`1 ${currency} =`}</Mono>}</span>
            <div className={cn(FIELD, "w-[124px] flex-none", errors.rate && "border-bad")}>
              <input aria-label={tx("Exchange rate")} aria-invalid={Boolean(errors.rate) || undefined} aria-describedby={rateNote} dir="ltr" inputMode="decimal" placeholder="0.00" value={rate}
                onChange={(event) => money.typeRate(event.target.value)}
                className="min-w-0 flex-1 border-0 bg-transparent p-0 font-mono text-[13.5px] tabular-nums text-t1 outline-none placeholder:text-t3" />
              <span className="text-[12.5px] text-t3">{currencyWord(HOME, language)}</span>
            </div>
            {automatic && !rateTyped && <span className="inline-flex h-5 items-center rounded-sm border border-blue-tint-edge bg-blue-tint px-[7px] text-[11.5px] font-medium text-primary-text">{tx("Automatic")}</span>}
            <span className="ms-auto">{pounds !== null ? <Amount minor={pounds} currency={HOME} whole={false} className="text-[15px] font-semibold text-t1" /> : null}</span>
          </div>
          <p id={rateNote} className={cn("m-0 text-[12.5px] leading-[1.5]", errors.rate ? "text-bad" : "text-t3")}>
            {errors.rate ? tx(errors.rate) : automatic && !rateTyped ? tx("Change it only if the bank charged a different rate.") : tx("No rate was entered for this month. Type it from your bank statement.")}
          </p>
        </div>
      )}

      <div className="flex flex-col gap-2">
        <span className="text-[12.5px] font-medium text-t2">{tx("Count it on")}</span>
        <SegmentedControl label={tx("Count it on")} value={mode} onValueChange={(next) => setMode(next as typeof mode)} className="self-start"
          options={[{ value: "company", label: tx("Whole company") }, { value: "service", label: tx("A service") }, { value: "client", label: tx("A client") }]} />
        {mode !== "company" && (
          <div className="mt-1 grid grid-cols-2 gap-3.5">
            {mode === "client" && (
              <V2Field label={tx("Client")} error={errors.client ? tx(errors.client) : null}>
                {readsClients
                  ? <V2Select label={tx("Client")} value={clientId} onValueChange={setClientId} placeholder={tx("Choose")} invalid={Boolean(errors.client)} options={clients.map((client) => ({ value: client.id, label: client.name }))} />
                  : <Soon><div className={cn(FIELD, "opacity-55")}>{tx("Hidden for your role")}</div></Soon>}
              </V2Field>
            )}
            <V2Field label={tx("Service")} error={errors.service ? tx(errors.service) : null}>
              <V2Select label={tx("Service")} value={service} onValueChange={setService} placeholder={tx("Choose")} invalid={Boolean(errors.service)}
                options={SERVICES.map((code) => ({ value: code, label: serviceName(code, tx) }))} />
            </V2Field>
          </div>
        )}
      </div>

      <V2Field label={tx("Paid from")} required error={errors.paidFrom ? tx(errors.paidFrom) : null}>
        {newCard ? (
          <V2Input aria-label={tx("Paid from")} value={paidFrom} maxLength={60} placeholder={tx("A name for the card or account, never its number")} onChange={(event) => setPaidFrom(event.target.value)} autoFocus />
        ) : (
          <V2Select label={tx("Paid from")} value={paidFrom} placeholder={tx("Choose")} invalid={Boolean(errors.paidFrom)}
            onValueChange={(next) => { if (next === NEW_CARD) { setNewCard(true); setPaidFrom(""); } else setPaidFrom(next); }}
            options={[...paidOptions.map((label) => ({ value: label, label })), { value: NEW_CARD, label: tx("Another card or account…") }]} />
        )}
      </V2Field>

      <div className="flex flex-col gap-3 rounded-xl bg-soft px-3.5 py-3">
        <div className="flex items-center"><span className="text-[13px] font-medium text-t1">{tx("It repeats")}</span><Switch className="ms-auto" aria-label={tx("It repeats")} checked={repeats} onCheckedChange={setRepeats} /></div>
        {repeats && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <SegmentedControl label={tx("It repeats")} value={cycle} onValueChange={(next) => setCycle(next as typeof cycle)} className="self-start"
            options={[{ value: "monthly", label: language === "ar" ? "كل شهر" : tx("Monthly") }, { value: "yearly", label: language === "ar" ? "كل سنة" : tx("Yearly") }]} />
          {vendor && <span className="text-[12.5px] leading-[1.5] text-t3">{nextDue ? tx("We will remind you before {day}.").replace("{day}", formatDayShortIn(nextDue, language)) : tx("No reminder: this vendor has no due day. Set it in Vendors.")}</span>}
          </div>
        )}
      </div>

      <V2Field label={tx("Receipt")} hint={receipt ? tx("You will confirm twice: once for the expense, once for the receipt.") : undefined} error={receiptProblem ? tx(receiptProblem) : null}>
        {receipt ? <ChosenReceipt file={receipt} onRemove={() => setReceipt(null)} /> : <ReceiptDrop onFile={setReceipt} onProblem={setReceiptProblem} />}
      </V2Field>

      <V2Field label={tx("Note")} hint={tx("Shown in the list as the description.")} htmlFor="expense-note">
        <V2Input id="expense-note" value={note} maxLength={500} onChange={(event) => setNote(event.target.value)} />
      </V2Field>
    </PanelSheet>
  );
}
