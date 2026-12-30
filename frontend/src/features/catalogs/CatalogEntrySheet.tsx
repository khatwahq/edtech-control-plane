import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Checkbox } from "@/components/ui/checkbox";
import { ChoiceField } from "@/components/ui/choice-field";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { FieldPair, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { CurrencyField } from "@/features/finance/CurrencyField";
import { amountText, parseAmount } from "@/features/finance/format";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { HOME } from "@/features/finance/fx";
import { useT } from "@/i18n";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type CatalogEntry, type CatalogList, MASCULINE, useAddCatalogEntryMutation, useEditCatalogEntryMutation } from "./catalogsApi";
import { addableCurrencies, currencyFullLabel, useCurrencies } from "./currencies";

const TITLES: Record<CatalogList, { add: string; edit: string; name: string; save: string }> = {
  providers: { add: "Add provider", edit: "Edit provider", name: "Provider name", save: "Save the provider" },
  plans: { add: "Add plan", edit: "Edit plan", name: "Plan name", save: "Save the plan" },
  regions: { add: "Add region", edit: "Edit region", name: "Region name", save: "Save the region" },
  os_images: { add: "Add OS image", edit: "Edit OS image", name: "OS image name", save: "Save the OS image" },
  currencies: { add: "Add currency", edit: "Edit currency", name: "Currency", save: "Save the currency" },
};
/** Why the pound cannot be hidden: the server refuses it (409 currency_of_totals). */
const OWN_TOTALS = "The panel's own totals are in this currency.";
const REFUSALS: Record<string, string> = {
  name_taken: "This name is already used.",
  default_hidden: "The default cannot be hidden: choose another default first.",
  list_full: "This list is full: nothing more can be added to it.",
  invalid_currency: "The panel does not know this currency.",
  currency_not_two_decimals: "This currency is not written with two decimals, so the panel cannot record it yet.",
  stale_version: "Someone else changed this meanwhile. Look at it again, then save.",
};

/** An entry as the form writes it. */
const typedOf = (entry?: CatalogEntry) => ({
  name: entry?.name ?? "",
  vcpu: String(entry?.vcpu ?? ""),
  ramGb: entry?.ram_mb ? String(entry.ram_mb / 1024) : "",
  disk: String(entry?.disk_gb ?? ""),
  currency: entry?.currency ?? "", // none yet: the list's default, until one is picked
  price: amountText(entry?.monthly_price_minor, entry?.currency || "EGP"),
  active: entry?.is_active ?? true,
  isDefault: entry?.is_default ?? false,
});
type Typed = ReturnType<typeof typedOf>;

/**
 * Add or edit one entry, in the side sheet of Screen 4. An edit names the version it was opened on. A refusal for a
 * newer one takes that version and its values, and keeps only the fields this person changed, each with what is saved
 * now beside it: the next save never undoes the other person's change unseen.
 */
export function CatalogEntrySheet({ list, entry: opened, listed, provider, prices, onClose }: {
  list: CatalogList;
  /** Absent: a new entry. */
  entry?: CatalogEntry;
  /** The names already in the list: a currency is not offered twice. */
  listed: string[];
  /** Regions and plans: the provider they belong to. */
  provider?: CatalogEntry;
  /** Whether this person reads and writes a plan's price (servers.costs). */
  prices: boolean;
  onClose: () => void;
}) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const [entry, setEntry] = useState(opened);
  const [typed, setTyped] = useState(() => typedOf(opened));
  const { preselect, offered } = useCurrencies(entry?.currency); // its price may stay in the currency saved now
  const { name, vcpu, ramGb, disk, price, active, isDefault } = typed;
  const currency = typed.currency || preselect;
  const put = (patch: Partial<Typed>) => setTyped((now) => ({ ...now, ...patch }));
  const saved = typedOf(entry);
  /** After someone else's change: what is saved now, where this form says something else. */
  const savedNow = (...keys: (keyof Typed)[]) => entry !== opened && keys.some((key) => typed[key] !== saved[key])
    ? fill("Saved now: {value}", { value: keys.map((key) => String(saved[key]) || "—").join(" ") }) : undefined;
  const [error, setError] = useState<unknown>(null);
  const [priceError, setPriceError] = useState<string | null>(null);
  const [currencyError, setCurrencyError] = useState<string | null>(null);
  const [add, adding] = useAddCatalogEntryMutation();
  const [edit, editing] = useEditCatalogEntryMutation();
  const busy = adding.isLoading || editing.isLoading;
  const plan = list === "plans";
  const money = list === "currencies";
  const words = TITLES[list];
  const masculine = MASCULINE.has(list);
  const title = fill(entry ? words.edit : words.add);
  const fields = fieldErrors(error);
  const code = (error as { code?: string } | null)?.code;
  const refusal = error && !Object.keys(fields).length ? (code && REFUSALS[code] ? fill(REFUSALS[code]) : fill(describeApiError(error))) : null;
  const wrong = (field: string) => fields[field]?.map((text) => fill(text)).join(" ");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setPriceError(null);
    setCurrencyError(null);
    const amount = plan && prices ? parseAmount(price, currency) : { minor: null, error: undefined };
    if (amount.error) {
      setPriceError(fill("Write the price in digits, with a dot before any decimals."));
      return;
    }
    if (amount.minor !== null && !currency) {
      setCurrencyError(fill("Choose a currency."));
      return;
    }
    // the RAM is typed in GB, as the board writes it, and kept in MB
    const values = {
      name: name.trim(),
      is_active: active,
      is_default: isDefault, // hiding the default is refused by the server: another one has to be chosen first
      ...(plan && { vcpu: Number(vcpu), ram_mb: Math.round(Number(ramGb) * 1024), disk_gb: Number(disk) }),
      ...(plan && prices && { monthly_price_minor: amount.minor, currency: amount.minor === null ? null : currency }),
    };
    const result = entry
      ? await edit({ list, id: entry.id, version: entry.version, ...values })
      : await add({ list, ...values, ...(provider && { provider: provider.id }) });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<CatalogEntry>(result.error);
      if (current) {
        const theirs = typedOf(current);
        const mine = Object.entries(typed).filter(([key, value]) => value !== saved[key as keyof Typed]);
        // a price and its currency stay together: neither is put beside the other person's half
        const priced = mine.some(([key]) => key === "price" || key === "currency") && { price, currency };
        setTyped({ ...theirs, ...Object.fromEntries(mine), ...priced });
        setEntry(current);
      }
      return;
    }
    toast.success(fill(masculine ? "{name} saved. · rule" : "{name} saved. · section", { name: values.name }));
    onClose();
  }

  // a price waits for a currency the server takes: the field asks for it
  const unpriced = plan && prices && !!price.trim() && currency !== "" && !offered(currency);
  const complete = !!name.trim() && (!plan || (Number(vcpu) >= 1 && Number(ramGb) > 0 && Number(disk) >= 1));
  const number = (label: string, key: "vcpu" | "ramGb" | "disk", field: string) => (
    <Field label={fill(label)} error={wrong(field)} hint={savedNow(key)} required>
      <Input type="number" min={field === "ram_mb" ? 0.5 : 1} step={field === "ram_mb" ? 0.5 : 1} dir="ltr" value={typed[key]}
        className="[appearance:textfield] rtl:text-end [&::-webkit-inner-spin-button]:m-0 [&::-webkit-inner-spin-button]:appearance-none" onChange={(event) => put({ [key]: event.target.value })} />
    </Field>
  );
  return (
    <Dialog open onOpenChange={(next) => { if (!next) onClose(); }}>
      <SheetFrame title={title} description={title}>
        <SheetForm onSubmit={(event) => void submit(event)} error={refusal} busy={busy || !complete || unpriced}
          submit={fill(words.save)}
          note={fill(plan ? "Editing a plan changes new servers only. Servers made earlier keep the specs they were made with."
            : money ? "This changes what new forms offer. What is already recorded keeps its currency." : "Editing this changes new forms only. Servers made earlier keep what they were made with.")}>
          {!money ? (
            <Field label={fill(words.name)} error={wrong("name")} hint={savedNow("name")} required>
              <Input value={name} maxLength={100} onChange={(event) => put({ name: event.target.value })} />
            </Field>
          ) : entry ? <p className="m-0 text-[15px] font-semibold text-t1">{currencyFullLabel(name, language)}</p> : (
            <Field label={fill(words.name)} error={wrong("name")} required>
              <ChoiceField label={fill(words.name)} value={name} onValueChange={(next) => put({ name: next })}
                placeholder={fill("Choose a currency")} searchLabel={fill("Search currencies")} noMatches={fill("No currency matches.")}
                options={addableCurrencies(listed).map((value) => ({ value, label: currencyFullLabel(value, language) }))} />
            </Field>
          )}
          {plan && (
            <>
              <FieldPair>
                {number("vCPU", "vcpu", "vcpu")}
                {number("RAM (GB)", "ramGb", "ram_mb")}
              </FieldPair>
              {number("Disk (GB) · section", "disk", "disk_gb")}
              {prices && (
                <FieldPair>
                  <Field label={fill("Cost / month")} error={priceError ?? wrong("monthly_price_minor")} hint={savedNow("price", "currency")}>
                    <Input inputMode="decimal" dir="ltr" className="rtl:text-end" value={price} onChange={(event) => put({ price: event.target.value, currency })} />
                  </Field>
                  <CurrencyField value={currency} own={entry?.currency ?? ""} onChange={(next) => put({ currency: next })} error={currencyError ?? wrong("currency")} />
                </FieldPair>
              )}
            </>
          )}
          {money && entry?.name === HOME && entry.is_active ? <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{fill(OWN_TOTALS)}</p> : <div className="flex items-center gap-2">
            <Checkbox id="catalog-active" checked={active} onCheckedChange={(value) => put({ active: value === true })} />
            <Label htmlFor="catalog-active">{fill(masculine ? "Active (shown in forms) · rule" : "Active (shown in forms)")}</Label>
          </div>}
          <div className="flex items-center gap-2">
            <Checkbox id="catalog-default" checked={isDefault} disabled={!active && !isDefault} onCheckedChange={(value) => put({ isDefault: value === true })} />
            <Label htmlFor="catalog-default">{provider ? fill("The default for {name}", { name: provider.name }) : fill("The default")}</Label>
          </div>
        </SheetForm>
      </SheetFrame>
    </Dialog>
  );
}
