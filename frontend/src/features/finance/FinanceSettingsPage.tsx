import { Info } from "lucide-react";
import { type FormEvent, useId, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { FINANCE_SETTINGS_PATH, SETTINGS_PATH } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { LeaveQuestion } from "@/features/settings/LeaveQuestion";
import { Card, Columns, HINT } from "@/features/settings/parts";
import { useT } from "@/i18n";
import { fieldErrors } from "@/lib/api/errorMessages";
import { formatExactIn } from "@/lib/datetime";

import { financeErrorText, isStale } from "./codes";
import { DateText, Soon } from "./expenses/bits";
import { LoadingLine } from "./expenses/states";
import { type FinanceSettings, type SettingsChange, useGetFinanceSettingsQuery, useLazyGetFinanceSettingsQuery, useUpdateFinanceSettingsMutation } from "./financeApi";
import { COUNT_SOURCE_TEXT, CURRENCY_RE, MODEL_TEXT, parseWhole, termsLine } from "./format";
import { TermsFields, TermsSummary } from "./Terms";
import { type TermsDraft, readTerms, toTermsDraft } from "./termsDraft";
import { useFinanceText } from "./text";

const MAX_DAYS = 365; // backend finance/models.py MAX_DAYS_SETTING: a bound
const FOOTER_MAX = 300; // backend finance/models.py INVOICE_FOOTER_MAX

interface Draft {
  terms: TermsDraft;
  count: string;
  paymentDays: string;
  overdueDays: string;
  footer: string;
}
/** The page's two forms: each saves only its own fields. */
type Part = "invoices" | "share";
const FIELDS: Record<Part, (keyof Draft)[]> = { invoices: ["paymentDays", "overdueDays", "footer"], share: ["terms", "count"] };

function toDraft(settings: FinanceSettings): Draft {
  return {
    terms: toTermsDraft(settings.commission_terms),
    count: settings.student_count_source ?? "",
    paymentDays: String(settings.payment_terms_days),
    overdueDays: String(settings.overdue_proposal_days),
    footer: settings.invoice_footer ?? "",
  };
}

/** A form's draft as the API takes it, or the errors to show. */
function readDraft(part: Part, draft: Draft, hidden: boolean): { change: SettingsChange; errors: Record<string, string> } {
  const errors: Record<string, string> = {};
  if (part === "invoices") {
    const days = (name: "paymentDays" | "overdueDays") => {
      const value = parseWhole(draft[name]);
      if (value !== null && !Number.isNaN(value) && value >= 1 && value <= MAX_DAYS) return value;
      errors[name] = "Give a whole number of days from 1 to 365.";
      return 0;
    };
    return { change: { payment_terms_days: days("paymentDays"), overdue_proposal_days: days("overdueDays"), invoice_footer: draft.footer.trim() }, errors };
  }
  const count = { student_count_source: (draft.count || null) as FinanceSettings["student_count_source"] };
  // hidden numbers are never sent: the form cannot see them, so it could only blank or overwrite them
  if (hidden) return { change: count, errors };
  if (!draft.terms.model) return { change: { commission_terms: null, ...count }, errors }; // no default terms
  const currency = draft.terms.currency.trim();
  if (currency && !CURRENCY_RE.test(currency)) errors.currency = "Give a currency as its three-letter ISO code, in capitals.";
  const read = readTerms(draft.terms, currency);
  Object.assign(errors, read.errors);
  return { change: { commission_terms: read.terms ? { ...read.terms, currency: currency || null } : null, ...count }, errors };
}

const same = (one: unknown, other: unknown) => JSON.stringify(one) === JSON.stringify(other);

/** Only what this person changed in a form: each field compared as the API would store it. */
function changedFields(part: Part, opened: Draft, draft: Draft, hidden: boolean): SettingsChange {
  const before = readDraft(part, opened, hidden).change;
  const now = readDraft(part, draft, hidden);
  const changes = Object.entries(now.change).filter(([key, value]) => !same(value, before[key as keyof SettingsChange]));
  // a field that cannot be read yet is a change all the same: Save then says what is wrong with it
  return Object.fromEntries(changes.length || !Object.keys(now.errors).length ? changes : Object.entries(now.change));
}

/** This person's edits kept on top of the settings as they are now. `saved`: the form whose edits are in them already. */
function rebase(fresh: Draft, opened: Draft, draft: Draft, saved?: Part): Draft {
  const kept = (Object.keys(fresh) as (keyof Draft)[]).filter((key) => !(saved && FIELDS[saved].includes(key)) && !same(draft[key], opened[key]));
  return { ...fresh, ...Object.fromEntries(kept.map((key) => [key, draft[key]])) };
}

/**
 * The edits of the finance settings (finance.manage, step-up finance.settings), saved on the version opened with only
 * the fields changed. When someone else saved meanwhile (409 stale_version), the settings are read again with this
 * person's edits kept on top, to review and save again.
 */
function useSettingsEdit(settings: FinanceSettings) {
  const { tx } = useFinanceText();
  const [version, setVersion] = useState(settings.version);
  const [opened, setOpened] = useState(() => toDraft(settings));
  const [draft, setDraft] = useState(opened);
  const [saving, setSaving] = useState<Part | null>(null);
  // the fields someone else changed meanwhile that this person changed too, as they are saved now
  const [theirs, setTheirs] = useState<{ settings: FinanceSettings; fields: (keyof Draft)[] } | null>(null);
  const [failed, setFailed] = useState<{ part: Part; error?: unknown; shown: Record<string, string> } | null>(null);
  const [save] = useUpdateFinanceSettingsMutation();
  const [reload] = useLazyGetFinanceSettingsQuery();
  const hidden = settings.commission === "hidden";

  const take = (fresh: FinanceSettings, saved?: Part) => {
    const next = toDraft(fresh);
    setDraft((current) => rebase(next, opened, current, saved));
    setOpened(next);
    setVersion(fresh.version);
  };
  async function submit(part: Part) {
    const { errors } = readDraft(part, draft, hidden);
    const changes = changedFields(part, opened, draft, hidden);
    if (saving) return;
    setFailed(Object.keys(errors).length ? { part, shown: errors } : null);
    if (Object.keys(errors).length || !Object.keys(changes).length) return;
    setSaving(part);
    const result = await save({ version, ...changes });
    if (result.data) {
      take(result.data, part);
      setTheirs((seen) => seen && { settings: result.data, fields: seen.fields.filter((key) => !FIELDS[part].includes(key)) });
      toast.success(tx("Finance settings saved."));
    } else {
      setFailed({ part, error: result.error, shown: {} });
      if (isStale(result.error)) {
        const fresh = await reload(undefined, false);
        if (fresh.data) {
          const now = toDraft(fresh.data);
          // in both cards: the new version is the one either of them saves on next. One said before stays until it is saved.
          const clashes = [...FIELDS.invoices, ...FIELDS.share].filter((key) => !same(draft[key], opened[key]) && !same(draft[key], now[key])
            && (!same(opened[key], now[key]) || theirs?.fields.includes(key)));
          setTheirs({ settings: fresh.data, fields: clashes });
          take(fresh.data);
        }
      }
    }
    setSaving(null);
  }
  return {
    draft, hidden, saving, submit, theirs,
    set: (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch })),
    dirty: (part: Part) => Object.keys(changedFields(part, opened, draft, hidden)).length > 0,
    problems: (part: Part) => (failed?.part === part ? { shown: failed.shown, error: failed.error, fields: fieldErrors(failed.error) } : { shown: {} as Record<string, string>, error: undefined, fields: {} as Record<string, string[]> }),
  };
}
type Edit = ReturnType<typeof useSettingsEdit>;

/** What someone else saved in the fields this person is changing: seen before it is replaced. */
function Theirs({ part, edit: { theirs } }: { part: Part; edit: Edit }) {
  const text = useFinanceText();
  const { tx } = text;
  const fields = theirs?.fields.filter((key) => FIELDS[part].includes(key)) ?? [];
  if (!theirs || !fields.length) return null;
  const { settings } = theirs;
  const terms = settings.commission_terms;
  const NOW: Record<keyof Draft, [string, string]> = {
    paymentDays: [tx("Due after"), tx("{n} days · state", { n: settings.payment_terms_days })],
    overdueDays: [tx("Suggest stopping the service after"), tx("{n} days · state", { n: settings.overdue_proposal_days })],
    footer: [tx("Invoice footer"), settings.invoice_footer || tx("Empty")],
    terms: [tx("Revenue share · section"), terms ? termsLine({ ...terms, rate_bp: terms.rate_bp ?? null, minimum_minor: terms.minimum_minor ?? null, bands: terms.bands ?? null }, terms.currency ?? "", text) : tx("No default share")],
    count: [tx("Students counted by"), settings.student_count_source ? tx(COUNT_SOURCE_TEXT[settings.student_count_source] ?? settings.student_count_source) : tx("Not chosen")],
  };
  return (
    <div role="status" className="rounded-lg bg-warn-tint px-3.5 py-3 text-[13px] leading-[1.65] text-warn-text">
      <p className="m-0">{tx("Someone else saved these too. Saving again puts yours in their place.")}</p>
      <ul className="m-0 list-none p-0">{fields.map((key) => <li key={key}>{NOW[key][0]}: <span dir="auto" className="font-medium">{NOW[key][1]}</span></li>)}</ul>
    </div>
  );
}

/** One card of the page that is a form of its own, with Save in its head. */
function FormCard({ part, title, edit, canManage, children }: { part: Part; title: string; edit: Edit; canManage: boolean; children: React.ReactNode }) {
  const { tx } = useFinanceText();
  const id = useId();
  const { error, fields } = edit.problems(part);
  return (
    <Card title={title} action={canManage && <Button type="submit" form={id} size="compact" loading={edit.saving === part} disabled={!edit.dirty(part) || edit.saving !== null}>{tx("Save")}</Button>}>
      <form id={id} onSubmit={(event: FormEvent) => { event.preventDefault(); void edit.submit(part); }}>
        <fieldset disabled={!canManage || edit.saving !== null} className="m-0 flex min-w-0 flex-col gap-4 border-0 p-0">
          <FormError message={error && !Object.keys(fields).length ? tx(financeErrorText(error)) : null} />
          <Theirs part={part} edit={edit} />
          {children}
        </fieldset>
      </form>
    </Card>
  );
}

function DaysField({ label, hint, value, error, onChange }: { label: string; hint: string; value: string; error?: string; onChange: (value: string) => void }) {
  const { tx } = useFinanceText();
  const id = useId();
  return (
    <Field label={label} hint={hint} error={error} htmlFor={id}>
      <span className="relative block w-full">
        <Input id={id} inputMode="numeric" maxLength={3} className="w-full pe-12" value={value} onChange={(event) => onChange(event.target.value)} />
        <span aria-hidden="true" className="pointer-events-none absolute end-2.5 top-1/2 -translate-y-1/2 text-[12.5px] text-t3">{tx("days · section")}</span>
      </span>
    </Field>
  );
}

function InvoicesCard({ edit, canManage, company }: { edit: Edit; canManage: boolean; company: string | null }) {
  const { tx } = useFinanceText();
  const { shown, fields } = edit.problems("invoices");
  const said = (texts?: string[]) => texts?.map((text) => tx(text)).join(" ");
  return (
    <FormCard part="invoices" title={tx("Invoices · section")} edit={edit} canManage={canManage}>
      <div className="grid gap-4 min-[560px]:grid-cols-2">
        <DaysField label={tx("Due after")} hint={tx("Counted from the day the invoice is issued.")} value={edit.draft.paymentDays}
          error={shown.paymentDays ? tx(shown.paymentDays) : said(fields.payment_terms_days)} onChange={(paymentDays) => edit.set({ paymentDays })} />
        <Soon block><LabeledSelect label={tx("Remind after")} value="" disabled onValueChange={() => undefined} options={[{ value: "", label: tx("No reminders yet") }]} hint={tx("A message to the client when an invoice is late.")} /></Soon>
        <DaysField label={tx("Suggest stopping the service after")} hint={tx("Days late. The panel only suggests it, and a person decides.")} value={edit.draft.overdueDays}
          error={shown.overdueDays ? tx(shown.overdueDays) : said(fields.overdue_proposal_days)} onChange={(overdueDays) => edit.set({ overdueDays })} />
      </div>
      <Field label={tx("Invoice footer")} error={said(fields.invoice_footer)} hint={tx("One line at the foot of every new invoice. Invoices already issued keep theirs.")}>
        <Textarea rows={2} maxLength={FOOTER_MAX} dir="auto" className="min-h-14 resize-none" value={edit.draft.footer} onChange={(event) => edit.set({ footer: event.target.value.replace(/\s*[\r\n]+\s*/g, " ") })} />
      </Field>
      <p className={HINT}>{tx("Invoice numbers are given automatically.")}</p>
      {!company && <p className="m-0 text-[13px] leading-[1.65] text-warn-text">{tx("The company name is empty, so no invoice is emailed.")} <Link to={SETTINGS_PATH} className="font-medium underline">{tx("Write it in General")}</Link></p>}
    </FormCard>
  );
}

/** The default revenue share a new contract version may copy. It starts empty: the panel never offers a rate of its own. */
function ShareCard({ edit, canManage, settings }: { edit: Edit; canManage: boolean; settings: FinanceSettings }) {
  const { tx } = useFinanceText();
  const { shown, fields } = edit.problems("share");
  const terms = settings.commission_terms;
  const currency = fields["commission_terms.currency"]?.[0];
  const hint = tx("Which count picks a client's student band. Until it is chosen, a student-band contract gives no revenue share line.");
  return (
    <FormCard part="share" title={tx("Revenue share · section")} edit={edit} canManage={canManage}>
      <p className={HINT}>{tx("The default a new contract starts from. A signed contract keeps the share it was signed with.")}</p>
      {edit.hidden ? (
        <p className="m-0 text-[13px] leading-[1.65] text-t2">{terms && <><span className="font-medium text-t1">{tx(MODEL_TEXT[terms.model] ?? terms.model)}</span>. </>}{tx("Your role does not see its numbers, so it cannot change them.")}</p>
      ) : canManage ? (
        <>
          <TermsFields draft={edit.draft.terms} onChange={(next) => edit.set({ terms: next })} errors={{ ...(currency && { currency }), ...shown }} withCurrency ownCurrency={terms?.currency} emptyLabel={tx("No default share")} />
          {!currency && <FormError message={fields.commission_terms?.map((text) => tx(text)).join(" ")} />}
        </>
      ) : terms ? <TermsSummary terms={{ ...terms, rate_bp: terms.rate_bp ?? null, minimum_minor: terms.minimum_minor ?? null, bands: terms.bands ?? null }} currency={terms.currency} />
        : <p className="m-0 text-[13px] text-t2">{tx("No default share yet. Each contract is given its own.")}</p>}
      <LabeledSelect label={tx("Students counted by")} value={edit.draft.count} hint={hint} disabled={!canManage || edit.saving !== null} onValueChange={(count) => edit.set({ count })}
        options={[{ value: "", label: tx("Not chosen") }, ...Object.entries(COUNT_SOURCE_TEXT).map(([value, label]) => ({ value, label: tx(label) }))]} />
      <FormError message={fields.student_count_source?.map((text) => tx(text)).join(" ")} />
    </FormCard>
  );
}

const WAYS = [
  { title: "Bank transfer", text: "Recorded by hand." },
  { title: "InstaPay", text: "Recorded by hand." },
  { title: "Mobile wallet", text: "Recorded by hand." },
  { title: "Cash", text: "Recorded by hand." },
];

/** Every way to pay is open today; the server keeps no choice of them yet, so the switches are on and wait for one. */
function WaysToPay() {
  const { tx } = useFinanceText();
  return (
    <Card title={tx("Ways to pay")} action={<StatusBadge>{tx("Soon")}</StatusBadge>}>
      <ul className="m-0 list-none p-0">
        {WAYS.map(({ title, text }) => (
          <li key={title} className="flex min-h-[58px] items-center gap-3 border-b border-line py-2.5 last:border-0">
            <span className="flex min-w-0 flex-1 flex-col gap-0.5"><span className="text-[13.5px] font-medium text-t1">{tx(title)}</span><span className="text-[12.5px] text-t3">{tx(text)}</span></span>
            <Soon><Switch checked disabled aria-label={tx(title)} /></Soon>
          </li>
        ))}
      </ul>
      <p className={HINT}>{tx("All of them can be recorded today. Turning one off comes later.")}</p>
    </Card>
  );
}

function WhereClientsPay() {
  const { tx } = useFinanceText();
  return (
    <Card title={tx("Where clients pay")} action={<StatusBadge>{tx("Soon")}</StatusBadge>}>
      <dl className="m-0">
        {["Bank", "Account", "Name on the account"].map((label) => (
          <div key={label} className="grid min-h-[39px] grid-cols-[minmax(0,132px)_minmax(0,1fr)] items-center gap-3 border-b border-line text-[13px] last:border-0"><dt className="text-t3">{tx(label)}</dt><dd className="m-0 text-t3">{tx("Not set · state")}</dd></div>
        ))}
      </dl>
      <p className="m-0 flex items-start gap-3 rounded-lg bg-soft p-3.5 text-[13px] leading-[1.65] text-t2"><Info aria-hidden="true" strokeWidth={1.75} className="mt-1 size-3.5 flex-none" />{tx("These will be printed on invoices. Which details to print is still to be decided.")}</p>
    </Card>
  );
}

function Settings({ settings }: { settings: FinanceSettings }) {
  const { tx } = useFinanceText();
  const { language } = useT();
  const canManage = hasPermission(useMe(), "finance.manage");
  const edit = useSettingsEdit(settings);
  return (
    <Columns>
      <div className="flex min-w-0 flex-col gap-5">
        <InvoicesCard edit={edit} canManage={canManage} company={settings.company_name} />
        <ShareCard edit={edit} canManage={canManage} settings={settings} />
        <p className={HINT}>{tx("Last changed")} <DateText>{formatExactIn(settings.updated_at, language)}</DateText>{!canManage && <>. {tx("Only someone who may change the finance settings can edit these.")}</>}</p>
      </div>
      <div className="flex min-w-0 flex-col gap-5"><WaysToPay /><WhereClientsPay /></div>
      <LeaveQuestion dirty={edit.dirty("invoices") || edit.dirty("share")} text={tx("Your changes to these settings are not saved.")} />
    </Columns>
  );
}

/**
 * Invoices (Screen 29), in Settings: when an invoice is due and what its foot says, and the default revenue share. Read
 * with finance.view or finance.manage, changed with finance.manage only.
 */
export function FinanceSettingsPage() {
  const { tx } = useFinanceText();
  const { currentData: settings, error, refetch } = useGetFinanceSettingsQuery();
  return (
    <SettingsFrame at={FINANCE_SETTINGS_PATH} title={tx("Settings")}>
      {error && !settings ? <QueryError title={tx("Could not load the finance settings")} error={error} retry={refetch} />
        : !settings ? <LoadingLine>{tx("Loading")}</LoadingLine> : <Settings settings={settings} />}
    </SettingsFrame>
  );
}
