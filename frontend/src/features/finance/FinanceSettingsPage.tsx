import { Pencil } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { fieldErrors } from "@/lib/api/errorMessages";
import { formatExact } from "@/lib/datetime";

import { financeErrorText, isStale } from "./codes";
import {
  type FinanceSettings, type SettingsChange, useGetFinanceSettingsQuery, useLazyGetFinanceSettingsQuery, useUpdateFinanceSettingsMutation,
} from "./financeApi";
import { COUNT_SOURCE_TEXT, CURRENCY_RE, MODEL_TEXT, parseWhole } from "./format";
import { TermsFields, TermsSummary } from "./Terms";
import { type TermsDraft, readTerms, toTermsDraft } from "./termsDraft";

const MAX_DAYS = 365; // backend finance/models.py MAX_DAYS_SETTING: a bound
const COMPANY_NAME_MAX = 200; // backend finance/models.py COMPANY_NAME_MAX
/** The name goes into an email's subject: one line, no control character (as the server checks). */
const hasControl = (text: string) => [...text].some((char) => char.charCodeAt(0) < 0x20 || char.charCodeAt(0) === 0x7f);

/** A section of the page, as the CRM's settings pages draw one (components/settings/LeadsSettings.tsx). */
function Section({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="bg-white rounded-2xl shadow-sm p-6 border border-gray-100">
      <h2 className="text-xl font-medium text-gray-800 mb-2">{title}</h2>
      <p className="text-sm text-gray-600 mb-4">{description}</p>
      {children}
    </section>
  );
}

function Value({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2 py-2 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="col-span-2 break-words text-foreground">{children}</dd>
    </div>
  );
}

interface Draft {
  terms: TermsDraft;
  count: string;
  paymentDays: string;
  overdueDays: string;
  company: string;
}

function toDraft(settings: FinanceSettings): Draft {
  return {
    terms: toTermsDraft(settings.commission_terms),
    count: settings.student_count_source ?? "",
    paymentDays: String(settings.payment_terms_days),
    overdueDays: String(settings.overdue_proposal_days),
    company: settings.company_name ?? "",
  };
}

type Read = { change: SettingsChange; errors: Record<string, string> };

/** The draft as the API takes it, or the errors to show. An empty model is "no default terms" (null). */
function readDraft(draft: Draft, hidden: boolean): Read {
  const errors: Record<string, string> = {};
  let terms: SettingsChange["commission_terms"] = null;
  // hidden numbers are never sent: the form cannot see them, so it could only blank or overwrite them
  if (!hidden && draft.terms.model) {
    const currency = draft.terms.currency.trim();
    if (currency && !CURRENCY_RE.test(currency)) errors.currency = "Give a currency as its three-letter ISO code, in capitals.";
    const read = readTerms(draft.terms, currency);
    Object.assign(errors, read.errors);
    if (read.terms) terms = { ...read.terms, currency: currency || null };
  }
  const days = (text: string, name: string) => {
    const value = parseWhole(text);
    if (value === null || Number.isNaN(value) || value < 1 || value > MAX_DAYS) {
      errors[name] = `Give a whole number of days from 1 to ${MAX_DAYS}.`;
      return 0;
    }
    return value;
  };
  const company = draft.company.trim();
  if (company.length > COMPANY_NAME_MAX || hasControl(company)) {
    errors.company = `Give the company's name on one line, at most ${COMPANY_NAME_MAX} characters.`;
  }
  return {
    change: {
      ...(hidden ? {} : { commission_terms: terms }),
      student_count_source: (draft.count || null) as FinanceSettings["student_count_source"],
      payment_terms_days: days(draft.paymentDays, "paymentDays"),
      overdue_proposal_days: days(draft.overdueDays, "overdueDays"),
      company_name: company,
    },
    errors,
  };
}

/** Only what this person changed: each field compared as the API would store it. */
function changedFields(opened: Draft, draft: Draft, hidden: boolean): SettingsChange {
  const before = readDraft(opened, hidden).change;
  const after = readDraft(draft, hidden).change;
  return Object.fromEntries(
    (Object.keys(after) as (keyof SettingsChange)[])
      .filter((key) => JSON.stringify(after[key]) !== JSON.stringify(before[key]))
      .map((key) => [key, after[key]]),
  );
}

/** This person's edits kept on top of the settings as they are now (after someone else's change). */
function rebase(fresh: Draft, opened: Draft, draft: Draft): Draft {
  const pick = <K extends keyof Draft>(key: K) => (JSON.stringify(draft[key]) !== JSON.stringify(opened[key]) ? draft[key] : fresh[key]);
  return {
    terms: pick("terms"), count: pick("count"), paymentDays: pick("paymentDays"), overdueDays: pick("overdueDays"), company: pick("company"),
  };
}

/**
 * Change the finance Settings (finance.manage, step-up finance.settings): saved on the version opened, with only the
 * fields this person changed. When someone else saved meanwhile (409 stale_version), the settings are reloaded with
 * this person's edits kept on top, to review and save again.
 */
function SettingsForm({ settings, onDone }: { settings: FinanceSettings; onDone: () => void }) {
  const [base, setBase] = useState(settings);
  const [opened, setOpened] = useState(() => toDraft(settings));
  const [draft, setDraft] = useState(opened);
  const [error, setError] = useState<unknown>(null);
  const [shown, setShown] = useState<Record<string, string>>({});
  const [save, saving] = useUpdateFinanceSettingsMutation();
  const [reload] = useLazyGetFinanceSettingsQuery();
  const hidden = settings.commission === "hidden";
  const changes = changedFields(opened, draft, hidden);
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving.isLoading) return;
    setError(null);
    const { errors } = readDraft(draft, hidden);
    setShown(errors);
    if (Object.keys(errors).length || !Object.keys(changes).length) return;
    const result = await save({ version: base.version, ...changes });
    if (result.error) {
      setError(result.error);
      if (isStale(result.error)) {
        const fresh = await reload(undefined, false);
        if (fresh.data) {
          const freshDraft = toDraft(fresh.data);
          setDraft(rebase(freshDraft, opened, draft));
          setOpened(freshDraft);
          setBase(fresh.data);
        }
      }
      return;
    }
    toast.success("Finance settings saved.");
    onDone();
  }

  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));
  return (
    <form onSubmit={submit} className="grid gap-6">
      <fieldset className="grid gap-4">
        <legend className="mb-2 text-base font-medium">Default commission terms</legend>
        {hidden ? (
          <p className="text-sm text-muted-foreground">
            The default terms are hidden: changing them needs clients.business_metrics too. Saving here leaves them as they are.
          </p>
        ) : (
          <>
            <TermsFields draft={draft.terms} onChange={(terms) => set({ terms })} errors={shown} withCurrency emptyLabel="No default terms" />
            <FormError message={fields.commission_terms?.join(" ")} />
          </>
        )}
      </fieldset>
      <LabeledSelect label="Student count for bands" value={draft.count}
        hint="Which count picks a client's student band. Until it is chosen, a student-band contract gives no commission line."
        onValueChange={(count) => set({ count })}
        options={[{ value: "", label: "Not chosen" }, ...Object.entries(COUNT_SOURCE_TEXT).map(([value, label]) => ({ value, label }))]} />
      <Field label="Payment terms (days)" hint="Days from an invoice's issue to its due date.">
        <Input inputMode="numeric" value={draft.paymentDays} onChange={(event) => set({ paymentDays: event.target.value })} />
      </Field>
      <FormError message={shown.paymentDays ?? fields.payment_terms_days?.join(" ")} />
      <Field label="Overdue days before a suspension proposal" hint="Days an invoice may stay unpaid before the panel proposes suspending the client.">
        <Input inputMode="numeric" value={draft.overdueDays} onChange={(event) => set({ overdueDays: event.target.value })} />
      </Field>
      <FormError message={shown.overdueDays ?? fields.overdue_proposal_days?.join(" ")} />
      <Field label="Company name" hint="Who an emailed invoice is from: its subject reads “Invoice <number> from <this name>”. Until it is set, no invoice is emailed.">
        <Input maxLength={COMPANY_NAME_MAX} value={draft.company} onChange={(event) => set({ company: event.target.value })} />
      </Field>
      <FormError message={shown.company ?? fields.company_name?.join(" ")} />
      <FormError message={error && !Object.keys(fields).length ? financeErrorText(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving.isLoading || !Object.keys(changes).length}>Save changes</Button>
      </DialogFooter>
    </form>
  );
}

function EditSettings({ settings }: { settings: FinanceSettings }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" className="gap-2"><Pencil className="h-4 w-4" aria-hidden="true" />Edit</Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Edit finance settings</DialogTitle>
          </DialogHeader>
          <DialogDescription>
            Saving asks for a code from your authenticator. A signed contract version keeps the terms it was given: a new
            default reaches only versions made after it.
          </DialogDescription>
          <SettingsForm settings={settings} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

/**
 * The finance Settings (design/finance.md §11.2), in the Settings area as the CRM's settings pages are: the default
 * commission terms a new contract version may copy, the student count that picks a band, and the two day counts.
 * Read with finance.view or finance.manage; changed with finance.manage only. The default terms start empty and are
 * shown as such: no rate is offered by the panel.
 */
export function FinanceSettingsPage() {
  const me = useMe();
  const canManage = hasPermission(me, "finance.manage");
  const { currentData: settings, error, refetch } = useGetFinanceSettingsQuery();
  const terms = settings?.commission_terms;
  const hidden = settings?.commission === "hidden";
  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-medium">Finance settings</h1>
        {canManage && settings && <EditSettings settings={settings} />}
      </div>
      {error ? (
        <QueryError title="Could not load the finance settings" error={error} retry={refetch} />
      ) : !settings ? (
        <Spinner />
      ) : (
        <>
          <Section title="Default commission terms"
            description="What a new contract version can copy when it is recorded. A version keeps its own copy: changing this never changes a signed version.">
            {terms && hidden ? (
              <dl className="divide-y divide-border text-sm">
                <Value label="Model">{MODEL_TEXT[terms.model] ?? terms.model}</Value>
                <Value label="Rates and amounts"><span className="text-muted-foreground">the default terms (hidden: needs clients.business_metrics)</span></Value>
              </dl>
            ) : terms ? <TermsSummary terms={{ ...terms, rate_bp: terms.rate_bp ?? null, minimum_minor: terms.minimum_minor ?? null, bands: terms.bands ?? null }} currency={terms.currency} /> : (
              <p className="text-sm text-muted-foreground">
                No default yet. A new contract version can still be given its own terms.
              </p>
            )}
            {terms && (
              <dl className="border-t border-border text-sm">
                <Value label="Currency">{terms.currency ?? <span className="text-muted-foreground">Each version's own</span>}</Value>
              </dl>
            )}
          </Section>
          <Section title="Student count for bands" description="Which of a client's student counts picks its band.">
            <dl>
              <Value label="Count">
                {settings.student_count_source ? COUNT_SOURCE_TEXT[settings.student_count_source] ?? settings.student_count_source
                  : <span className="text-muted-foreground">Not chosen: a student-band contract gives no commission line yet</span>}
              </Value>
            </dl>
          </Section>
          <Section title="Invoices" description="When an issued invoice is due, and when an unpaid one leads to a suspension proposal.">
            <dl className="divide-y divide-border">
              <Value label="Payment terms">{`${settings.payment_terms_days} days`}</Value>
              <Value label="Suspension proposal">{`${settings.overdue_proposal_days} days overdue`}</Value>
            </dl>
          </Section>
          <Section title="Invoice email" description="Who an emailed invoice is from. The email's body is the invoice as issued, sent to a client contact.">
            <dl>
              <Value label="Company name">
                {settings.company_name ?? <span className="text-muted-foreground">Not set: no invoice is emailed until it is</span>}
              </Value>
            </dl>
          </Section>
          <p className="text-xs text-muted-foreground">
            Last changed {formatExact(settings.updated_at)}.{canManage ? "" : " Only someone with finance.manage can change these."}
          </p>
        </>
      )}
    </section>
  );
}
