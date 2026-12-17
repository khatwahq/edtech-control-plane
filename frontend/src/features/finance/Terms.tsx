import { Plus, Trash2 } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { LabeledSelect } from "@/components/ui/select-field";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

import type { CommissionTerms } from "./financeApi";
import { MODEL_HINT, MODEL_TEXT, NEW_MODELS, formatMinor, formatRate, minimumLabel, modelUses } from "./format";
import { MAX_BANDS, type TermsDraft } from "./termsDraft";

/**
 * The commission terms fields (design/finance.md §11.1): the model, then only the numbers it uses. Every number starts
 * empty unless the terms being changed already carry it: the panel never offers a rate of its own.
 */
export function TermsFields({ draft, onChange, errors, withCurrency, emptyLabel }: {
  draft: TermsDraft;
  onChange: (next: TermsDraft) => void;
  errors: Record<string, string>;
  /** The Settings' default has its own currency (optional); a contract's terms take the version's. */
  withCurrency?: boolean;
  /** When given, "" is a choice of its own ("No default terms"); else the model must be chosen. */
  emptyLabel?: string;
}) {
  const uses = modelUses(draft.model);
  const set = (patch: Partial<TermsDraft>) => onChange({ ...draft, ...patch });
  const setBand = (index: number, patch: Partial<TermsDraft["bands"][number]>) =>
    set({ bands: draft.bands.map((band, at) => (at === index ? { ...band, ...patch } : band)) });
  return (
    <div className="grid gap-4">
      <LabeledSelect label="Commission model" value={draft.model}
        hint={draft.model ? MODEL_HINT[draft.model] : undefined}
        onValueChange={(model) => set({
          model,
          // a band table starts with its first band from 1 student, its rate empty (negotiated until one is typed)
          bands: model === "student_band" && !draft.bands.length ? [{ from: "1", rate: "" }] : draft.bands,
        })}
        options={[
          emptyLabel ? { value: "", label: emptyLabel } : { value: "", label: "Choose a model", disabled: true },
          ...NEW_MODELS.map((model) => ({ value: model, label: MODEL_TEXT[model]! })),
        ]} />
      <FormError message={errors.model} />
      {uses.bands && (
        <fieldset className="grid gap-3 rounded-2xl border border-ui-line bg-ui-card p-4">
          <legend className="px-1 text-sm font-medium">Student bands</legend>
          <p className="text-sm text-ui-ink-muted">
            From each student count, the whole month's paid orders at that rate. Leave a rate empty when it is negotiated per
            contract.
          </p>
          {draft.bands.map((band, index) => (
            <div key={index} className="grid gap-2">
              <div className="flex items-end gap-2">
                <label className="grid flex-1 gap-1 text-sm">
                  <span>{`Band ${index + 1}: from students`}</span>
                  <Input inputMode="numeric" className="h-10" value={band.from}
                    onChange={(event) => setBand(index, { from: event.target.value })} />
                </label>
                <label className="grid flex-1 gap-1 text-sm">
                  <span>{`Band ${index + 1}: rate (%)`}</span>
                  <Input inputMode="decimal" className="h-10" value={band.rate} placeholder="Negotiated"
                    onChange={(event) => setBand(index, { rate: event.target.value })} />
                </label>
                <Button type="button" variant="ghost" size="icon" aria-label={`Remove band ${index + 1}`}
                  className="h-10 w-10 text-red-600 hover:bg-red-50 hover:text-red-800"
                  onClick={() => set({ bands: draft.bands.filter((_, at) => at !== index) })}>
                  <Trash2 className="h-4 w-4" aria-hidden="true" />
                </Button>
              </div>
              <FormError message={errors[`band-${index}`]} />
            </div>
          ))}
          <div>
            <Button type="button" variant="outline" size="sm" disabled={draft.bands.length >= MAX_BANDS}
              onClick={() => set({ bands: [...draft.bands, { from: "", rate: "" }] })}>
              <Plus className="mr-1 h-4 w-4" aria-hidden="true" />Add band
            </Button>
          </div>
        </fieldset>
      )}
      {uses.rate && (
        <>
          <Field label={draft.model === "student_band" ? "Rate for a negotiated band (%)" : "Rate (%)"}
            hint={draft.model === "student_band" ? "Used for a band without its own rate. Leave empty when there is none." : "Leave empty while it is not agreed: there is no commission line without it."}>
            <Input inputMode="decimal" value={draft.rate} onChange={(event) => set({ rate: event.target.value })} />
          </Field>
          <FormError message={errors.rate} />
        </>
      )}
      {uses.minimum && (
        <>
          <Field label={minimumLabel(draft.model)}
            hint={draft.model === "flat" ? "Leave empty while it is not agreed: there is no commission line without it." : "Leave empty for no minimum."}>
            <Input inputMode="decimal" value={draft.minimum} onChange={(event) => set({ minimum: event.target.value })} />
          </Field>
          <FormError message={errors.minimum} />
        </>
      )}
      {withCurrency && draft.model && (
        <>
          <Field label="Currency" hint="Its three-letter code, in capitals. Leave empty to use each contract version's currency.">
            <Input maxLength={3} autoCapitalize="characters" value={draft.currency}
              onChange={(event) => set({ currency: event.target.value.toUpperCase() })} />
          </Field>
          <FormError message={errors.currency} />
        </>
      )}
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2 py-2">
      <dt className="text-ui-ink-muted">{label}</dt>
      <dd className="col-span-2 break-words text-ui-ink">{children}</dd>
    </div>
  );
}

/** Commission terms in words: the model, then the numbers it uses, each "Not set" when the terms carry none. */
export function TermsSummary({ terms, currency }: {
  terms: Pick<CommissionTerms, "model" | "rate_bp" | "minimum_minor" | "bands"> & { cap_minor?: number | null; tiers?: CommissionTerms["tiers"] };
  /** The currency the amounts are in. */
  currency: string | null;
}) {
  const uses = modelUses(terms.model);
  const notSet = <span className="text-ui-ink-muted">Not set</span>;
  return (
    <dl className="divide-y divide-ui-line text-sm">
      <Row label="Model">{MODEL_TEXT[terms.model] ?? terms.model}</Row>
      {uses.bands && (
        <Row label="Student bands">
          {terms.bands?.length ? (
            <Table aria-label="Student bands" className="w-auto">
              <TableHeader className="bg-ui-sunken"><TableRow><TableHead>From students</TableHead><TableHead>Rate</TableHead></TableRow></TableHeader>
              <TableBody>
                {terms.bands.map((band) => (
                  <TableRow key={band.from_students}>
                    <TableCell className="tabular-nums">{band.from_students.toLocaleString()}</TableCell>
                    <TableCell className="tabular-nums">{band.rate_bp === null ? "Negotiated per contract" : formatRate(band.rate_bp)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : notSet}
        </Row>
      )}
      {uses.rate && (
        <Row label={terms.model === "student_band" ? "Rate for a negotiated band" : "Rate"}>
          {terms.rate_bp === null ? notSet : formatRate(terms.rate_bp)}
        </Row>
      )}
      {uses.minimum && (
        <Row label={minimumLabel(terms.model)}>
          {terms.minimum_minor === null ? notSet : formatMinor(terms.minimum_minor, currency)}
        </Row>
      )}
      {terms.model === "tiered" && (
        <Row label="Tiers">
          {terms.tiers?.length
            ? terms.tiers.map((tier) => `from ${formatMinor(tier.from_minor, currency)}: ${formatRate(tier.rate_bp)}`).join("; ")
            : formatRate(terms.rate_bp)}
        </Row>
      )}
      {terms.cap_minor !== undefined && terms.cap_minor !== null && <Row label="Cap per month">{formatMinor(terms.cap_minor, currency)}</Row>}
    </dl>
  );
}
