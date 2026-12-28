import { Lock } from "lucide-react";
import { type FormEvent, type ReactNode, useId, useState } from "react";
import { toast } from "sonner";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { financeReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { Soon } from "@/features/finance/expenses/bits";
import { LoadingLine } from "@/features/finance/expenses/states";
import { type FinanceSettings, useGetFinanceSettingsQuery, useLazyGetFinanceSettingsQuery, useUpdateFinanceSettingsMutation } from "@/features/finance/financeApi";
import { type Language, type Theme, usePreferences } from "@/i18n";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatInstantDayIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { LeaveQuestion } from "./LeaveQuestion";

const COMPANY_NAME_MAX = 200;
const SAMPLE_DAY = "2026-12-04T10:00:00Z";
const LABEL = "text-[13px] font-medium text-t1";
const HINT = "m-0 text-[12.5px] leading-[1.65] text-t3";

function Card({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-4 rounded-xl border border-line p-[18px]">
      <div className="flex min-h-6 items-center gap-2.5"><h2 className="m-0 text-[15px] font-semibold text-t1">{title}</h2>{action && <span className="ms-auto">{action}</span>}</div>
      {children}
    </section>
  );
}

/** A value of the whole panel that nobody changes from here: shown with a lock. */
function Fixed({ label, hint, children }: { label: string; hint: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <span className={LABEL}>{label}</span>
      <StatusBadge className="w-fit"><Lock aria-hidden="true" strokeWidth={1.75} className="size-3" />{children}</StatusBadge>
      <p className={HINT}>{hint}</p>
    </div>
  );
}

/** The company name an invoice carries: the finance settings hold it, so their readers see it and finance.manage changes it. */
function CompanyName({ settings, formId, onDirty, onBusy }: { settings: FinanceSettings; formId: string; onDirty: (dirty: boolean) => void; onBusy: (busy: boolean) => void }) {
  const fill = useFilledBoardText();
  const canManage = hasPermission(useMe(), "finance.manage");
  // the value and version this change is made on: as opened, as saved, or as a 409 stale_version found them
  const [opened, setOpened] = useState({ name: settings.company_name ?? "", version: settings.version });
  const [name, setName] = useState(opened.name);
  const [other, setOther] = useState<string | null>(null);
  const [reload] = useLazyGetFinanceSettingsQuery();
  const [save, { error, isLoading }] = useUpdateFinanceSettingsMutation();
  const fields = fieldErrors(error);

  const change = (next: string) => { setName(next); onDirty(next.trim() !== opened.name); };
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (isLoading || name.trim() === opened.name) return;
    onBusy(true);
    const result = await save({ version: opened.version, company_name: name.trim() });
    onBusy(false);
    if (result.data) {
      const saved = result.data.company_name ?? "";
      setOpened({ name: saved, version: result.data.version });
      setName(saved);
      setOther(null);
      onDirty(false);
      toast.success(fill("Company name saved."));
      return;
    }
    // someone else changed the finance settings meanwhile: nothing was saved. Read them again and keep this name on
    // screen, beside theirs when they changed the same thing, to save again on the new version
    if ((result.error as Partial<ApiError> | undefined)?.code === "stale_version") {
      const { data: fresh } = await reload();
      if (!fresh) return;
      const theirs = fresh.company_name ?? "";
      setOther(theirs !== opened.name && theirs !== name.trim() ? theirs : null);
      setOpened({ name: theirs, version: fresh.version });
      onDirty(name.trim() !== theirs);
    }
  }

  return (
    <form id={formId} onSubmit={submit} className="flex flex-col gap-2">
      <label htmlFor={`${formId}-name`} className={LABEL}>{fill("Company name")}</label>
      <Input id={`${formId}-name`} value={name} maxLength={COMPANY_NAME_MAX} disabled={!canManage || isLoading} onChange={(event) => change(event.target.value)} />
      <p className={HINT}>{fill("It is printed on every invoice. No invoice is emailed while it is empty.")}</p>
      <FormError message={fields.company_name?.map((text) => fill(text)).join(" ") ?? (error ? fill(describeApiError(error)) : null)} />
      {other !== null && <p className="m-0 text-[13px] text-t2">{other ? fill("The saved name is now: {name}", { name: other }) : fill("The saved name is now empty.")}</p>}
    </form>
  );
}

function Workspace() {
  const fill = useFilledBoardText();
  const me = useMe();
  const formId = useId();
  const canRead = financeReaders.some((key) => hasPermission(me, key));
  const settings = useGetFinanceSettingsQuery(undefined, { skip: !canRead });
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  return (
    <Card title={fill("Workspace")} action={hasPermission(me, "finance.manage") && <Button type="submit" form={formId} size="compact" loading={busy} disabled={!dirty}>{fill("Save")}</Button>}>
      {canRead && (settings.data ? <CompanyName settings={settings.data} formId={formId} onDirty={setDirty} onBusy={setBusy} />
        : settings.isError ? <QueryError compact title={fill("Could not load the company name")} error={settings.error} retry={settings.refetch} /> : <LoadingLine>{fill("Loading")}</LoadingLine>)}
      <div className="grid gap-4 min-[560px]:grid-cols-2">
        <Fixed label={fill("Time zone")} hint={fill("Every date and time in the panel is in Cairo time.")}><span dir="ltr">Africa/Cairo</span></Fixed>
        <Fixed label={fill("Currency")} hint={fill("The panel's own totals are in this currency.")}>{fill("EGP · Egyptian pound")}</Fixed>
      </div>
      <LeaveQuestion dirty={dirty} text={fill("The new company name is not saved.")} />
    </Card>
  );
}

/** The board's notification choices. The server keeps none of them per person yet, so all are off, disabled and "Soon". */
const NOTIFICATIONS = [
  { title: "Overdue invoices", text: "When an invoice passes its due date." },
  { title: "New support tickets", text: "When a client writes to support." },
  { title: "Deployment results", text: "Succeeded or failed." },
  { title: "Follow-ups due", text: "Leads you promised to get back to." },
];

function Notifications() {
  const fill = useFilledBoardText();
  return (
    <Card title={fill("Notifications")} action={<StatusBadge>{fill("Soon")}</StatusBadge>}>
      <ul className="m-0 list-none p-0">
        {NOTIFICATIONS.map(({ title, text }) => (
          <li key={title} className="flex min-h-[58px] items-center gap-3 border-b border-line py-2.5 last:border-0">
            <span className="flex min-w-0 flex-1 flex-col gap-0.5"><span className="text-[13.5px] font-medium text-t1">{fill(title)}</span><span className="text-[12.5px] text-t3">{fill(text)}</span></span>
            <Soon><Switch checked={false} disabled aria-label={fill(title)} /></Soon>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function MyDisplay() {
  const fill = useFilledBoardText();
  const { language, preferences, setLanguage, setTheme, t } = usePreferences();
  return (
    <Card title={fill("My language and display")}>
      <div className="flex flex-col gap-2">
        <span className={LABEL}>{fill("Language")}</span>
        <SegmentedControl label={fill("Language")} value={language} onValueChange={(value) => setLanguage(value as Language)} options={[{ value: "en", label: "English" }, { value: "ar", label: "العربية" }]} />
        <p className={HINT}>{fill("Saved for you only. In Arabic the whole panel runs right to left.")}</p>
      </div>
      <div className="flex flex-col gap-2">
        <span className={LABEL}>{fill("Theme")}</span>
        <SegmentedControl label={fill("Theme")} value={preferences.theme ?? "auto"} onValueChange={(value) => setTheme(value === "auto" ? null : (value as Theme))}
          options={[{ value: "light", label: t("theme.light") }, { value: "dark", label: t("theme.dark") }, { value: "auto", label: t("userMenu.followSystem") }]} />
      </div>
      <Fixed label={fill("Date format")} hint={fill("Dates are written with the month's name, so day and month are never mixed up.")}><time dateTime={SAMPLE_DAY}>{formatInstantDayIn(SAMPLE_DAY, language)}</time></Fixed>
    </Card>
  );
}

/** General (Screen 27), the first tab of Settings and open to everyone: their own language and theme are here. */
export function GeneralPage() {
  const fill = useFilledBoardText();
  return (
    <SettingsFrame at="/settings" title={fill("Settings")}>
      <div className="grid grid-cols-1 items-start gap-6 min-[1240px]:grid-cols-[minmax(0,1fr)_380px]">
        <div className="flex min-w-0 flex-col gap-5"><Workspace /><Notifications /></div>
        <MyDisplay />
      </div>
    </SettingsFrame>
  );
}
