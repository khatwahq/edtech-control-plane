import { Plus, Trash2 } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { LabeledSelect } from "@/components/ui/select-field";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

import type { CommissionTerms } from "./financeApi";
import { MODEL_HINT, MODEL_TEXT, NEW_MODELS, minimumLabel, modelUses } from "./format";
import { MAX_BANDS, type TermsDraft } from "./termsDraft";
import { useFinanceText } from "./text";

const isZero = (text: string) => /^0+(\.0*)?$/.test(text.trim());

function ZeroNote({ children }: { children: string }) {
  return <p role="status" className="m-0 text-[12.5px] text-warn-text">{children}</p>;
}

/**
 * The commission terms fields (design/finance.md §11.1): the model, then only the numbers it uses. Every number starts
 * empty unless the terms being changed already carry it: the panel never offers a rate of its own.
 */
export function TermsFields({ draft, onChange, errors, withCurrency, emptyLabel, models = NEW_MODELS }: {
  draft: TermsDraft;
  onChange: (next: TermsDraft) => void;
  errors: Record<string, string>;
  /** The Settings' default has its own currency (optional); a contract's terms take the version's. */
  withCurrency?: boolean;
  /** When given, "" is a choice of its own ("No default terms"); else the model must be chosen. */
  emptyLabel?: string;
  /** The models offered: a contract's own terms also take a fixed amount per order. */
  models?: readonly string[];
}) {
  const { tx } = useFinanceText();
  const uses = modelUses(draft.model);
  const say = (error?: string) => error && tx(error);
  const set = (patch: Partial<TermsDraft>) => onChange({ ...draft, ...patch });
  const setBand = (index: number, patch: Partial<TermsDraft["bands"][number]>) =>
    set({ bands: draft.bands.map((band, at) => (at === index ? { ...band, ...patch } : band)) });
  return (
    <div className="grid gap-4">
      <LabeledSelect label={tx("Commission model")} value={draft.model}
        hint={draft.model ? tx(MODEL_HINT[draft.model]!) : undefined}
        onValueChange={(model) => set({
          model,
          // a band table starts with its first band from 1 student, its rate empty (negotiated until one is typed)
          // the flat model's minimum is its monthly fee: neither is ever filled in from the other
          minimum: (model === "flat") === (draft.model === "flat") ? draft.minimum : "",
          bands: model === "student_band" && !draft.bands.length ? [{ from: "1", rate: "" }] : draft.bands,
        })}
        options={[
          emptyLabel ? { value: "", label: emptyLabel } : { value: "", label: tx("Choose a model"), disabled: true },
          ...models.map((model) => ({ value: model, label: tx(MODEL_TEXT[model]!) })),
        ]} />
      <FormError message={say(errors.model)} />
      {uses.bands && (
        <fieldset className="grid gap-3 rounded-lg border border-gray-200 p-4">
          <legend className="px-1 text-sm font-medium">{tx("Student bands")}</legend>
          <p className="text-sm text-muted-foreground">
            {tx("From each student count, the whole month's paid orders at that rate. Leave a rate empty when it is negotiated per contract.")}
          </p>
          {draft.bands.map((band, index) => (
            <div key={index} className="grid gap-2">
              <div className="flex items-end gap-2">
                <label className="grid flex-1 gap-1 text-sm">
                  <span>{tx("Band {n}: from students", { n: index + 1 })}</span>
                  <Input inputMode="numeric" value={band.from}
                    onChange={(event) => setBand(index, { from: event.target.value })} />
                </label>
                <label className="grid flex-1 gap-1 text-sm">
                  <span>{tx("Band {n}: rate (%)", { n: index + 1 })}</span>
                  <Input inputMode="decimal" value={band.rate} placeholder={tx("Negotiated")}
                    onChange={(event) => setBand(index, { rate: event.target.value })} />
                </label>
                <Button type="button" variant="ghost" size="icon" aria-label={tx("Remove band {n}", { n: index + 1 })}
                  className="size-8 text-bad hover:bg-bad-tint"
                  onClick={() => set({ bands: draft.bands.filter((_, at) => at !== index) })}>
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </Button>
              </div>
              <FormError message={say(errors[`band-${index}`])} />
            </div>
          ))}
          <div>
            <Button type="button" variant="outline" size="sm" disabled={draft.bands.length >= MAX_BANDS}
              onClick={() => set({ bands: [...draft.bands, { from: "", rate: "" }] })}>
              <Plus className="me-1 h-4 w-4" aria-hidden="true" />{tx("Add band")}
            </Button>
          </div>
        </fieldset>
      )}
      {uses.rate && (
        <>
          <Field label={tx(draft.model === "student_band" ? "Rate for a negotiated band (%)" : "Rate (%)")}
            hint={tx(draft.model === "student_band" ? "Used for a band without its own rate. Leave empty when there is none." : "Leave empty while it is not agreed: there is no commission line without it.")}>
            <Input inputMode="decimal" value={draft.rate} onChange={(event) => set({ rate: event.target.value })} />
          </Field>
          <FormError message={say(errors.rate)} />
        </>
      )}
      {uses.perOrder && (
        <>
          <Field label={tx("Amount per order")} hint={tx("Taken for each paid order. Leave empty while it is not agreed: there is no commission line without it.")}>
            <Input inputMode="decimal" dir="ltr" placeholder="0.00" className="font-mono tabular-nums" value={draft.perOrder} onChange={(event) => set({ perOrder: event.target.value })} />
          </Field>
          <FormError message={say(errors.perOrder)} />
          {isZero(draft.perOrder) && <ZeroNote>{tx("An amount of 0 per order bills nothing.")}</ZeroNote>}
        </>
      )}
      {(uses.minimum || uses.perOrder) && (
        <>
          <Field label={tx(minimumLabel(draft.model))}
            hint={tx(draft.model === "flat" ? "Leave empty while it is not agreed: there is no commission line without it." : "Leave empty for no minimum.")}>
            <Input inputMode="decimal" value={draft.minimum} onChange={(event) => set({ minimum: event.target.value })} />
          </Field>
          <FormError message={say(errors.minimum)} />
        </>
      )}
      {uses.perOrder && (
        <>
          <Field label={tx("Cap per month")} hint={tx("Leave empty for no cap.")}>
            <Input inputMode="decimal" value={draft.cap} onChange={(event) => set({ cap: event.target.value })} />
          </Field>
          <FormError message={say(errors.cap)} />
          {isZero(draft.cap) && <ZeroNote>{tx("A cap of 0 bills nothing. Leave it empty for no cap.")}</ZeroNote>}
        </>
      )}
      {withCurrency && draft.model && (
        <>
          <Field label={tx("Currency")} hint={tx("Its three-letter code, in capitals. Leave empty to use each contract version's currency.")}>
            <Input maxLength={3} autoCapitalize="characters" value={draft.currency}
              onChange={(event) => set({ currency: event.target.value.toUpperCase() })} />
          </Field>
          <FormError message={say(errors.currency)} />
        </>
      )}
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2 py-2">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="col-span-2 break-words text-foreground">{children}</dd>
    </div>
  );
}

/** Commission terms in words: the model, then the numbers it uses, each "Not set" when the terms carry none. */
export function TermsSummary({ terms, currency }: {
  terms: Pick<CommissionTerms, "model" | "rate_bp" | "minimum_minor" | "bands"> & { cap_minor?: number | null; per_order_minor?: number | null; tiers?: CommissionTerms["tiers"] };
  /** The currency the amounts are in. */
  currency: string | null;
}) {
  const { tx, money, rate } = useFinanceText();
  const uses = modelUses(terms.model);
  const notSet = <span className="text-muted-foreground">{tx("Not set")}</span>;
  return (
    <dl className="divide-y divide-border text-sm">
      <Row label={tx("Model")}>{tx(MODEL_TEXT[terms.model] ?? terms.model)}</Row>
      {uses.bands && (
        <Row label={tx("Student bands")}>
          {terms.bands?.length ? (
            <Table aria-label={tx("Student bands")} className="w-auto">
              <TableHeader><TableRow><TableHead>{tx("From students")}</TableHead><TableHead>{tx("Rate")}</TableHead></TableRow></TableHeader>
              <TableBody>
                {terms.bands.map((band) => (
                  <TableRow key={band.from_students}>
                    <TableCell className="tabular-nums">{band.from_students.toLocaleString()}</TableCell>
                    <TableCell className="tabular-nums">{band.rate_bp === null ? tx("Negotiated per contract") : rate(band.rate_bp)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : notSet}
        </Row>
      )}
      {uses.rate && (
        <Row label={tx(terms.model === "student_band" ? "Rate for a negotiated band" : "Rate")}>
          {terms.rate_bp === null ? notSet : rate(terms.rate_bp)}
        </Row>
      )}
      {uses.perOrder && (
        <Row label={tx("Amount per order")}>{terms.per_order_minor == null ? notSet : money(terms.per_order_minor, currency)}</Row>
      )}
      {(uses.minimum || (uses.perOrder && terms.minimum_minor !== null)) && (
        <Row label={tx(minimumLabel(terms.model))}>
          {terms.minimum_minor === null ? notSet : money(terms.minimum_minor, currency)}
        </Row>
      )}
      {terms.model === "tiered" && (
        <Row label={tx("Tiers")}>
          {terms.tiers?.length
            ? terms.tiers.map((tier) => tx("from {amount}: {rate}", { amount: money(tier.from_minor, currency), rate: rate(tier.rate_bp) })).join("; ")
            : rate(terms.rate_bp)}
        </Row>
      )}
      {terms.cap_minor !== undefined && terms.cap_minor !== null && <Row label={tx("Cap per month")}>{money(terms.cap_minor, currency)}</Row>}
    </dl>
  );
}
