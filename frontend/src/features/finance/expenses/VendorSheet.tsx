import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { Soon } from "./bits";
import { expenseErrorKey, isStale } from "./codes";
import { type Vendor, useCreateVendorMutation, useGetVendorsQuery, useUpdateVendorMutation } from "./expensesApi";
import { FIELD, V2Field, V2Input, V2Select } from "./fields";
import { PanelSheet } from "./overlays";
import { cn } from "@/lib/utils";

const CURRENCIES = ["EUR", "USD", "EGP"];
const NEW_CARD = "__new__";

/**
 * Add or edit a vendor (the board's "Add or edit a vendor" form, in the drawer). The API keeps a name, what it is for, the
 * usual currency and the card or account label; the billing kind, the due day and the owner of the board have no field
 * there yet, so they stay in place, disabled. A vendor is never deleted: it is switched off from the list.
 */
export function VendorSheet({ open, onOpenChange, vendor }: { open: boolean; onOpenChange: (open: boolean) => void; vendor: Vendor | null }) {
  const tx = useBoardText();
  const vendors = useGetVendorsQuery();
  const [create, creating] = useCreateVendorMutation();
  const [update, updating] = useUpdateVendorMutation();
  const [name, setName] = useState(vendor?.name ?? "");
  const [purpose, setPurpose] = useState(vendor?.purpose ?? "");
  const [currency, setCurrency] = useState(vendor?.currency ?? "");
  const [card, setCard] = useState(vendor?.paid_from ?? "");
  const [newCard, setNewCard] = useState(false);
  const [problem, setProblem] = useState<{ name?: string; form?: string }>({});
  const cards = [...new Set([...(vendors.currentData?.results ?? []).map((row) => row.paid_from), card].filter(Boolean))].sort();

  async function submit() {
    if (!name.trim()) { setProblem({ name: tx("Write a name.") }); return; }
    setProblem({});
    const body = { name: name.trim(), purpose: purpose.trim(), currency, paid_from: card.trim() };
    const result = vendor ? await update({ id: vendor.id, ...body, version: vendor.version }) : await create(body);
    if ("error" in result) {
      const text = tx(expenseErrorKey(result.error));
      setProblem(isStale(result.error) || !/name/i.test(String((result.error as { code?: string }).code)) ? { form: text } : { name: text });
      return;
    }
    toast.success(tx(vendor ? "Vendor saved" : "Vendor added"));
    onOpenChange(false);
  }

  return (
    <PanelSheet open={open} onOpenChange={onOpenChange} title={tx(vendor ? "Edit vendor" : "Add vendor")} description={tx("Add or edit a vendor")}
      footer={(
        <div className="flex flex-col gap-3 border-t border-line px-6 py-4">
          {problem.form && <p role="alert" className="m-0 text-[12.5px] leading-[1.5] text-bad">{problem.form}</p>}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="large" onClick={() => onOpenChange(false)}>{tx("Cancel")}</Button>
            <Button size="large" loading={creating.isLoading || updating.isLoading} onClick={() => void submit()}>{tx("Save vendor")}</Button>
          </div>
        </div>
      )}>
      <div className="grid grid-cols-2 gap-3.5">
        <V2Field label={tx("Name")} required error={problem.name} htmlFor="vendor-name"><V2Input id="vendor-name" value={name} maxLength={100} aria-invalid={Boolean(problem.name) || undefined} onChange={(event) => setName(event.target.value)} /></V2Field>
        <V2Field label={tx("What it is for")} htmlFor="vendor-purpose"><V2Input id="vendor-purpose" value={purpose} maxLength={200} onChange={(event) => setPurpose(event.target.value)} /></V2Field>
      </div>
      <V2Field label={tx("Billing")} required>
        <Soon><div className="self-start opacity-55"><SegmentedControl label={tx("Billing")} value="subscription" onValueChange={() => undefined}
          options={[{ value: "prepaid", label: tx("Prepaid wallet") }, { value: "postpaid", label: tx("Postpaid card") }, { value: "subscription", label: tx("Subscription") }, { value: "yearly", label: tx("Yearly") }]} /></div></Soon>
      </V2Field>
      <div className="grid grid-cols-2 gap-3.5">
        <V2Field label={tx("Due day")}><Soon><div className={cn(FIELD, "opacity-55")}>{tx("Choose")}</div></Soon></V2Field>
        <V2Field label={tx("Currency")}>
          <V2Select label={tx("Currency")} value={currency} onValueChange={setCurrency} placeholder={tx("Choose")} options={[...new Set([...CURRENCIES, ...(currency ? [currency] : [])])].map((code) => ({ value: code, label: code }))} />
        </V2Field>
      </div>
      <div className="grid grid-cols-2 gap-3.5">
        <V2Field label={tx("Card")}>
          {newCard
            ? <V2Input aria-label={tx("Card")} value={card} maxLength={60} placeholder={tx("A name for the card or account, never its number")} onChange={(event) => setCard(event.target.value)} autoFocus />
            : <V2Select label={tx("Card")} value={card} placeholder={tx("Choose")} onValueChange={(next) => { if (next === NEW_CARD) { setNewCard(true); setCard(""); } else setCard(next); }}
              options={[...cards.map((label) => ({ value: label, label })), { value: NEW_CARD, label: tx("Another card or account…") }]} />}
        </V2Field>
        <V2Field label={tx("Owner · section")}><Soon><div className={cn(FIELD, "opacity-55")}>{tx("Choose")}</div></Soon></V2Field>
      </div>
    </PanelSheet>
  );
}
