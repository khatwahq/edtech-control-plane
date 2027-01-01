import { useEffect, useId, useRef, useState } from "react";
import { toast } from "sonner";

import { CurrenciesUnread } from "@/features/catalogs/CurrenciesUnread";
import { useCurrencies } from "@/features/catalogs/currencies";
import { ManageListLink } from "@/features/lists/ManageListLink";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import { formatMonthLongIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import type { ApiError } from "@/lib/api/errors";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { Soon } from "./bits";
import { expenseErrorKey } from "./codes";
import { type Billing, type Vendor, useCreateVendorMutation, useGetVendorOwnersQuery, useGetVendorsQuery, useUpdateVendorMutation } from "./expensesApi";
import { V2Field, V2Input, V2Select } from "./fields";
import { BILLING_TEXT, dayOfMonth } from "./helpers";

const NEW_CARD = "__new__";
const NONE = "__none__";
/** The form's order, as the board draws it. */
const KINDS: Billing[] = ["prepaid", "postpaid", "subscription", "yearly"];
const HINT: Record<Billing, string> = {
  subscription: "Has a due day, so we can remind you.",
  postpaid: "Billed after use, every month on the same day.",
  yearly: "Due once a year.",
  prepaid: "No due day. You top it up when needed.",
};
/** The field a refusal belongs to; any other one is said at the end of the form. */
const FIELD_OF: Record<string, "name" | "billing" | "due" | "owner" | "currency"> = {
  name_required: "name", name_taken: "name", invalid_billing: "billing", due_day_not_used: "due", due_month_not_used: "due", incomplete_due_date: "due", invalid_owner: "owner",
  currency_not_listed: "currency", invalid_currency: "currency",
};

/**
 * One card of the board's "Add or edit a vendor" section, under the list: its head and due fields follow the way the vendor
 * bills. Saving asks for a code. A vendor is never deleted: it is switched off from the list.
 */
export function VendorForm({ vendor, onClose }: { vendor: Vendor | null; onClose: () => void }) {
  const tx = useBoardText();
  const { language } = useT();
  const vendors = useGetVendorsQuery();
  const owners = useGetVendorOwnersQuery();
  const [create, creating] = useCreateVendorMutation();
  const [update, updating] = useUpdateVendorMutation();
  const [name, setName] = useState(vendor?.name ?? "");
  const [purpose, setPurpose] = useState(vendor?.purpose ?? "");
  const [billing, setBilling] = useState<Billing | null>(vendor?.billing ?? null);
  const [day, setDay] = useState(vendor?.due_day ? String(vendor.due_day) : "");
  const [month, setMonth] = useState(vendor?.due_month ? String(vendor.due_month) : "");
  const [currency, setCurrency] = useState(vendor?.currency ?? "");
  // its own and those it was billed in stay offered, hidden or not, also after another one is picked
  const currencies = useCurrencies(vendor?.currency, ...(vendor?.billed_in ?? []));
  const lost = currency !== "" && !currencies.offered(currency); // hidden in Settings since it was picked
  const [card, setCard] = useState(vendor?.paid_from ?? "");
  const [newCard, setNewCard] = useState(false);
  const [owner, setOwner] = useState(vendor?.owner?.id ?? "");
  const [problem, setProblem] = useState<{ name?: string; billing?: string; due?: string; owner?: string; currency?: string; form?: string }>({});
  const id = useId();
  const section = useRef<HTMLElement>(null);
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => {
    section.current?.scrollIntoView?.({ block: "nearest" });
    first.current?.focus({ preventScroll: true });
  }, []);

  const cards = [...new Set([...(vendors.currentData?.results ?? []).map((row) => row.paid_from), card].filter(Boolean))].sort();
  const people = owners.currentData?.results ?? [];
  // an owner who has left stays readable, so saving something else does not take them off
  const choices = vendor?.owner && !people.some((row) => row.id === vendor.owner!.id) ? [vendor.owner, ...people] : people;
  const days = Array.from({ length: 31 }, (_, i) => ({ value: String(i + 1), label: tx("{day} of the month").replace("{day}", dayOfMonth(i + 1, language)) }));
  const months = Array.from({ length: 12 }, (_, i) => ({ value: String(i + 1), label: formatMonthLongIn(`2026-${String(i + 1).padStart(2, "0")}`, language) }));

  async function submit() {
    if (creating.isLoading || updating.isLoading) return;
    const found: typeof problem = {};
    if (!name.trim()) found.name = tx("Write a name.");
    if (!billing) found.billing = tx("Choose how the vendor bills.");
    if (billing === "yearly" && Boolean(day) !== Boolean(month)) found.due = tx("Give the due day and its month together, or neither.");
    setProblem(found);
    if (Object.keys(found).length || !billing) return;
    const body = {
      name: name.trim(), purpose: purpose.trim(), currency, paid_from: card.trim(), billing, owner: owner || null,
      due_day: billing !== "prepaid" && day ? Number(day) : null, due_month: billing === "yearly" && month ? Number(month) : null,
    };
    const result = vendor ? await update({ id: vendor.id, ...body, version: vendor.version }) : await create(body);
    if ("error" in result) {
      setProblem({ [FIELD_OF[(result.error as ApiError).code] ?? "form"]: tx(expenseErrorKey(result.error)) });
      return;
    }
    toast.success(tx(vendor ? "Vendor saved" : "Vendor added"));
    onClose();
  }

  const title = tx(vendor ? "Edit vendor" : "Add vendor");
  const dueDay = (
    <V2Field label={tx("Due day")} error={problem.due}>
      <V2Select label={tx("Due day")} value={day} onValueChange={(next) => setDay(next === NONE ? "" : next)} placeholder={tx("Choose")} options={[...days, ...(day ? [{ value: NONE, label: tx("Not set · control") }] : [])]} />
    </V2Field>
  );
  const currencyField = (
    <V2Field label={tx("Currency")} manage={<ManageListLink list="currencies" />} error={lost ? tx("Choose a currency.") : problem.currency}>
      <V2Select label={tx("Currency")} value={currencies.offered(currency)} onValueChange={setCurrency} placeholder={tx(currencies.loading ? "Loading" : "Choose")} invalid={lost || Boolean(problem.currency)} options={currencies.options} />
      <CurrenciesUnread from={currencies} />
    </V2Field>
  );
  return (
    <section ref={section} aria-label={vendor ? `${title}: ${vendor.name}` : title} className="min-w-0">
        <form noValidate className="flex min-w-0 flex-col overflow-hidden rounded-[14px] border border-line" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
          <div className="flex min-h-[45px] items-center gap-3 border-b border-line bg-soft px-[18px] py-3">
            {billing ? <><StatusBadge tone="blue" dot>{tx(BILLING_TEXT[billing])}</StatusBadge><span className="text-[12.5px] text-t3">{tx(HINT[billing])}</span></>
              : <span className="text-[12.5px] text-t3">{title}</span>}
          </div>
          <div className="flex min-w-0 flex-col gap-4 p-[18px]">
            <div className="grid grid-cols-2 items-start gap-3.5">
              <V2Field label={tx("Name")} required error={problem.name} htmlFor={`${id}-name`}><V2Input ref={first} id={`${id}-name`} value={name} maxLength={100} aria-invalid={Boolean(problem.name) || undefined} onChange={(event) => setName(event.target.value)} /></V2Field>
              <V2Field label={tx("What it is for · section")} htmlFor={`${id}-purpose`}><V2Input id={`${id}-purpose`} value={purpose} maxLength={200} onChange={(event) => setPurpose(event.target.value)} /></V2Field>
            </div>
            <V2Field label={tx("Billing")} required error={problem.billing}>
              <SegmentedControl label={tx("Billing")} value={billing ?? ""} onValueChange={(next) => { setBilling(next as Billing); setProblem({}); }} className="max-w-full flex-wrap self-start"
                options={KINDS.map((kind) => ({ value: kind, label: tx(BILLING_TEXT[kind]) }))} />
            </V2Field>
            <div className={cn("grid items-start gap-3.5 sm:grid-cols-2", billing !== "prepaid" && "grid-cols-[2fr_3fr]")}>
              {billing === "prepaid" ? <V2Field label={tx("Remind me")}><Soon block><V2Select disabled label={tx("Remind me")} value="low" onValueChange={() => {}} options={[{ value: "low", label: tx("When it runs low") }]} /></Soon></V2Field> : dueDay}
              {billing === "yearly" ? (
                <V2Field label={tx("Due month")}>
                  <V2Select label={tx("Due month")} value={month} onValueChange={(next) => setMonth(next === NONE ? "" : next)} placeholder={tx("Choose")} options={[...months, ...(month ? [{ value: NONE, label: tx("Not set · control") }] : [])]} />
                </V2Field>
              ) : currencyField}
            </div>
            {billing === "yearly" && <div className="grid grid-cols-[3fr_2fr] items-start sm:grid-cols-2 gap-3.5">{currencyField}</div>}
            <div className="grid grid-cols-2 items-start gap-3.5">
              <V2Field label={tx("Card")}>
                {newCard
                  ? <V2Input aria-label={tx("Card")} value={card} maxLength={60} placeholder={tx("A name for the card or account, never its number")} onChange={(event) => setCard(event.target.value)} autoFocus />
                  : <V2Select label={tx("Card")} value={card} placeholder={tx("Choose")} onValueChange={(next) => { if (next === NEW_CARD) { setNewCard(true); setCard(""); } else setCard(next); }}
                    options={[...cards.map((label) => ({ value: label, label })), { value: NEW_CARD, label: tx("Another card or account…") }]} />}
              </V2Field>
              <V2Field label={tx("Owner · section")} error={problem.owner ?? (owners.isError ? tx("We could not load the staff list.") : null)}>
                <V2Select label={tx("Owner · section")} value={owner} placeholder={tx("Choose")} onValueChange={(next) => setOwner(next === NONE ? "" : next)}
                  options={[...choices.map((row) => ({ value: row.id, label: row.name })), ...(owner ? [{ value: NONE, label: tx("Nobody") }] : [])]} />
              </V2Field>
            </div>
            {problem.form && <p role="alert" className="m-0 text-[12.5px] leading-[1.5] text-bad">{problem.form}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={onClose}>{tx("Cancel")}</Button>
              <Button type="submit" loading={creating.isLoading || updating.isLoading} disabled={lost}>{tx("Save vendor")}</Button>
            </div>
          </div>
        </form>
    </section>
  );
}
