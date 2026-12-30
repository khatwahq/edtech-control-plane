import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Checkbox } from "@/components/ui/checkbox";
import { Dialog } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { FieldPair, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { LabeledSelect } from "@/components/ui/select-field";
import { currencyWord } from "@/features/finance/expenses/expenseMath";
import { amountText, parseAmount } from "@/features/finance/format";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { useT } from "@/i18n";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type CatalogEntry, type CatalogList, useAddCatalogEntryMutation, useEditCatalogEntryMutation } from "./catalogsApi";

const CURRENCIES = ["EUR", "USD", "EGP"];
const TITLES: Record<CatalogList, { add: string; edit: string; name: string; save: string }> = {
  providers: { add: "Add provider", edit: "Edit provider", name: "Provider name", save: "Save the provider" },
  plans: { add: "Add plan", edit: "Edit plan", name: "Plan name", save: "Save the plan" },
  regions: { add: "Add region", edit: "Edit region", name: "Region name", save: "Save the region" },
  os_images: { add: "Add OS image", edit: "Edit OS image", name: "OS image name", save: "Save the OS image" },
};
const REFUSALS: Record<string, string> = {
  name_taken: "This name is already used.",
  default_hidden: "The default cannot be hidden: choose another default first.",
  stale_version: "Someone else changed this meanwhile. Look at it again, then save.",
};

/**
 * Add or edit one entry, in the side sheet of Screen 4. An edit names the version it was opened on; a refusal for a
 * newer one takes the new version, keeps what this person typed and says so.
 */
export function CatalogEntrySheet({ list, entry: opened, provider, prices, onClose }: {
  list: CatalogList;
  /** Absent: a new entry. */
  entry?: CatalogEntry;
  /** Regions and plans: the provider they belong to. */
  provider?: CatalogEntry;
  /** Whether this person reads and writes a plan's price (servers.costs). */
  prices: boolean;
  onClose: () => void;
}) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const [entry, setEntry] = useState(opened);
  const [name, setName] = useState(opened?.name ?? "");
  const [vcpu, setVcpu] = useState(String(opened?.vcpu ?? ""));
  const [ramGb, setRamGb] = useState(opened?.ram_mb ? String(opened.ram_mb / 1024) : "");
  const [disk, setDisk] = useState(String(opened?.disk_gb ?? ""));
  const [currency, setCurrency] = useState(opened?.currency || "EUR");
  const [price, setPrice] = useState(amountText(opened?.monthly_price_minor, opened?.currency || "EUR"));
  const [active, setActive] = useState(opened?.is_active ?? true);
  const [isDefault, setDefault] = useState(opened?.is_default ?? false);
  const [error, setError] = useState<unknown>(null);
  const [priceError, setPriceError] = useState<string | null>(null);
  const [add, adding] = useAddCatalogEntryMutation();
  const [edit, editing] = useEditCatalogEntryMutation();
  const busy = adding.isLoading || editing.isLoading;
  const plan = list === "plans";
  const words = TITLES[list];
  const title = fill(entry ? words.edit : words.add);
  const fields = fieldErrors(error);
  const code = (error as { code?: string } | null)?.code;
  const refusal = error && !Object.keys(fields).length ? (code && REFUSALS[code] ? fill(REFUSALS[code]) : describeApiError(error)) : null;
  const wrong = (field: string) => fields[field]?.join(" ");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setPriceError(null);
    const amount = plan && prices ? parseAmount(price, currency) : { minor: null, error: undefined };
    if (amount.error) {
      setPriceError(fill("Write the price in digits, with a dot before any decimals."));
      return;
    }
    // the RAM is typed in GB, as the board writes it, and kept in MB
    const values = {
      name: name.trim(),
      is_active: active,
      is_default: isDefault,
      ...(plan && { vcpu: Number(vcpu), ram_mb: Math.round(Number(ramGb) * 1024), disk_gb: Number(disk) }),
      ...(plan && prices && { monthly_price_minor: amount.minor, currency: amount.minor === null ? null : currency }),
    };
    const result = entry
      ? await edit({ list, id: entry.id, version: entry.version, ...values })
      : await add({ list, ...values, ...(provider && { provider: provider.id }) });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<CatalogEntry>(result.error);
      if (current) setEntry(current);
      return;
    }
    toast.success(fill("{name} saved.", { name: values.name }));
    onClose();
  }

  const complete = !!name.trim() && (!plan || (Number(vcpu) >= 1 && Number(ramGb) > 0 && Number(disk) >= 1));
  const number = (label: string, value: string, set: (next: string) => void, field: string) => (
    <Field label={fill(label)} error={wrong(field)} required>
      <Input type="number" min={field === "ram_mb" ? 0.5 : 1} step={field === "ram_mb" ? 0.5 : 1} dir="ltr" value={value} onChange={(event) => set(event.target.value)} />
    </Field>
  );
  return (
    <Dialog open onOpenChange={(next) => { if (!next) onClose(); }}>
      <SheetFrame title={title} description={title}>
        <SheetForm onSubmit={(event) => void submit(event)} error={refusal} busy={busy || !complete}
          submit={fill(words.save)}
          note={fill(plan ? "Editing a plan changes new servers only. Servers made earlier keep the specs they were made with." : "Editing this changes new forms only. Servers made earlier keep what they were made with.")}>
          <Field label={fill(words.name)} error={wrong("name")} required>
            <Input value={name} maxLength={100} dir="auto" onChange={(event) => setName(event.target.value)} />
          </Field>
          {plan && (
            <>
              <FieldPair>
                {number("vCPU", vcpu, setVcpu, "vcpu")}
                {number("RAM (GB)", ramGb, setRamGb, "ram_mb")}
              </FieldPair>
              {number("Disk (GB) · section", disk, setDisk, "disk_gb")}
              {prices && (
                <FieldPair>
                  <Field label={fill("Cost / month")} error={priceError ?? wrong("monthly_price_minor")}>
                    <Input inputMode="decimal" dir="ltr" value={price} onChange={(event) => setPrice(event.target.value)} />
                  </Field>
                  <LabeledSelect label={fill("Currency")} value={currency} onValueChange={setCurrency} error={wrong("currency")}
                    options={[...new Set([...CURRENCIES, currency])].map((value) => ({ value, label: currencyWord(value, language) }))} />
                </FieldPair>
              )}
            </>
          )}
          <div className="flex items-center gap-2">
            <Checkbox id="catalog-active" checked={active} onCheckedChange={(value) => { setActive(value === true); if (value !== true) setDefault(false); }} />
            <Label htmlFor="catalog-active">{fill("Active (shown in forms)")}</Label>
          </div>
          <div className="flex items-center gap-2">
            <Checkbox id="catalog-default" checked={isDefault} disabled={!active} onCheckedChange={(value) => setDefault(value === true)} />
            <Label htmlFor="catalog-default">{provider ? fill("The default for {name}", { name: provider.name }) : fill("The default")}</Label>
          </div>
        </SheetForm>
      </SheetFrame>
    </Dialog>
  );
}
