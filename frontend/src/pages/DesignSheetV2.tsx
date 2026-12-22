import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ChoiceField } from "@/components/ui/choice-field";
import { FormField, TextControl } from "@/components/ui/form-field";
import type { ChoiceOption } from "@/components/ui/searchable-select";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { useT } from "@/i18n";

function Block({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3.5">
      <div>
        <h2 className="m-0 text-section font-semibold text-t1">{title}</h2>
        {note && <p className="m-0 mt-1 max-w-2xl text-meta text-t3">{note}</p>}
      </div>
      {children}
    </section>
  );
}

function Labelled({ label, children }: { label: string; children: ReactNode }) {
  return <div className="flex min-w-0 flex-col gap-2.5"><div className="text-meta font-medium text-t3">{label}</div>{children}</div>;
}

/** The panel v2 tokens and components (Slice A): reference only, nothing on this page changes anything. */
export function DesignSheetV2() {
  const { t } = useT();
  const [stage, setStage] = useState("uat");
  const [filter, setFilter] = useState("all");
  const [theme, setTheme] = useState("auto");
  const [plan, setPlan] = useState("vps20");
  const [region, setRegion] = useState("");
  const [country, setCountry] = useState("");
  const [sound, setSound] = useState(true);
  const [alerts, setAlerts] = useState(false);
  const [keep, setKeep] = useState(true);
  const [copy, setCopy] = useState(false);
  const [name, setName] = useState("Bluebird Tutors");

  const stages: ChoiceOption[] = [
    { value: "uat", label: t("ds2.stageUat") },
    { value: "live", label: t("ds2.stageLive"), locked: true, lockedReason: t("ds2.afterFirstDeploy") },
  ];
  const plans: ChoiceOption[] = [
    { value: "vps10", label: "Cloud VPS 10", detail: "4 vCPU · 8 GB · 75 GB", isDefault: true },
    { value: "vps20", label: "Cloud VPS 20", detail: "6 vCPU · 12 GB · 100 GB" },
    { value: "vps30", label: "Cloud VPS 30", detail: "8 vCPU · 24 GB · 200 GB" },
    { value: "vps40", label: "Cloud VPS 40", detail: "12 vCPU · 48 GB · 250 GB" },
    { value: "vps50", label: "Cloud VPS 50", detail: "16 vCPU · 64 GB · 300 GB" },
  ];
  const regions: ChoiceOption[] = [
    { value: "eu-de", label: t("ds2.region.eu-de") }, { value: "eu-uk", label: t("ds2.region.eu-uk") }, { value: "us-east", label: t("ds2.region.us-east") },
    { value: "us-central", label: t("ds2.region.us-central") }, { value: "us-west", label: t("ds2.region.us-west") }, { value: "asia-sg", label: t("ds2.region.asia-sg") },
    { value: "asia-jp", label: t("ds2.region.asia-jp") }, { value: "au-syd", label: t("ds2.region.au-syd") },
  ];
  const countries: ChoiceOption[] = Array.from({ length: 24 }, (_, index) => ({ value: `c${index}`, label: t("ds2.countryN", { n: index + 1 }) }));
  const filters = [
    { value: "all", label: t("sheet.filterAll") }, { value: "sales", label: t("sheet.filterSales") },
    { value: "money", label: t("sheet.filterMoney") }, { value: "fleet", label: t("sheet.filterFleet") },
  ];
  const noMatches = t("ds2.noMatches");

  return (
    <div className="flex flex-col gap-9 border-t border-line pt-9">
      <Block title={t("ds2.buttonsTitle")} note={t("ds2.buttonsNote")}>
        <div className="grid grid-cols-[repeat(5,max-content)] items-center gap-x-6 gap-y-3.5 text-meta text-t3">
          {(["primary", "secondary", "ghost", "danger", "dangerConfirm"] as const).map((variant) => {
            const map = { primary: "default", secondary: "secondary", ghost: "ghost", danger: "danger", dangerConfirm: "dangerConfirm" } as const;
            const text = variant === "primary" ? t("ds2.addClient") : variant === "secondary" ? t("ds2.newLead") : variant === "ghost" ? t("ds2.cancel") : variant === "danger" ? t("ds2.abandonRun") : t("ds2.abandon");
            return (
              <div key={variant} className="contents">
                <Button variant={map[variant]}>{text}</Button>
                <Button variant={map[variant]} disabled>{text}</Button>
                <Button variant={map[variant]} loading>{text}</Button>
                <Button variant={map[variant]} size="lg">{text}</Button>
                <Button variant={map[variant]} size="sm">{text}</Button>
              </div>
            );
          })}
          <span>{t("ds2.rest")}</span><span>{t("ds2.disabled")}</span><span>{t("ds2.loading")}</span><span>{t("ds2.large")}</span><span>{t("ds2.small")}</span>
        </div>
      </Block>

      <Block title={t("ds2.formsTitle")} note={t("ds2.formsNote")}>
        <div className="grid max-w-4xl grid-cols-1 gap-6 md:grid-cols-3">
          <FormField label={t("ds2.clientName")} required requiredLabel={t("ds2.required")}>
            <TextControl value={name} onChange={(event) => setName(event.target.value)} />
          </FormField>
          <FormField label={t("ds2.whatsapp")} help={t("ds2.whatsappHelp")}>
            <TextControl placeholder="chat.whatsapp.com/…" dir="ltr" />
          </FormField>
          <FormField label={t("ds2.serverAddress")} error={t("ds2.serverAddressError")}>
            <TextControl defaultValue="203.0.113." dir="ltr" />
          </FormField>
          <FormField label={t("ds2.disabledField")}>
            <TextControl disabled value={t("ds2.notAvailable")} readOnly />
          </FormField>
        </div>
        <Labelled label={t("ds2.readOnlyTitle")}>
          <div className="flex max-w-md flex-col rounded-[10px] border border-line-panel bg-surface">
            {[[t("ds2.stage"), <StatusBadge key="s" tone="blue" dot>UAT</StatusBadge>], [t("ds2.server"), <StatusBadge key="n" mono>demo-staging-1</StatusBadge>],
              [t("ds2.version"), <StatusBadge key="v" mono>v1.3.1</StatusBadge>], [t("ds2.fingerprint"), <StatusBadge key="f" mono locked>SHA256:4f9a…c21b</StatusBadge>]].map(([label, value], index) => (
              <div key={String(label)} className={`grid min-h-11 grid-cols-[130px_1fr] items-center px-4 ${index ? "border-t border-line" : ""}`}>
                <span className="text-meta text-t3">{label}</span><span>{value}</span>
              </div>
            ))}
          </div>
          <p className="m-0 max-w-xl text-meta text-t3">{t("ds2.readOnlyNote")}</p>
        </Labelled>
      </Block>

      <Block title={t("ds2.choiceTitle")} note={t("ds2.choiceNote")}>
        <div className="grid max-w-5xl grid-cols-1 gap-7 md:grid-cols-3">
          <Labelled label={t("ds2.segmentedFilter")}>
            <SegmentedControl label={t("ds2.segmentedFilter")} value={filter} onValueChange={setFilter} options={filters} />
          </Labelled>
          <Labelled label={t("ds2.segmentedLocked")}>
            <SegmentedControl size="sm" label={t("ds2.segmentedLocked")} value={stage} onValueChange={setStage} options={stages.map((o) => ({ value: o.value, label: o.label, locked: o.locked, lockedReason: o.lockedReason }))} />
          </Labelled>
          <Labelled label={t("ds2.theme")}>
            <SegmentedControl size="sm" label={t("ds2.theme")} value={theme} onValueChange={setTheme}
              options={[{ value: "light", label: t("ds2.light") }, { value: "dark", label: t("ds2.dark") }, { value: "auto", label: t("ds2.auto") }]} />
          </Labelled>
          <FormField label={t("ds2.plan")} required requiredLabel={t("ds2.required")}>
            <ChoiceField value={plan} onValueChange={setPlan} options={plans} label={t("ds2.plan")} placeholder={t("ds2.choosePlan")} defaultLabel={t("ds2.default")}
              footer={<span className="text-primary-text">{t("ds2.managePlans")}</span>} />
          </FormField>
          <FormField label={t("ds2.region")} error={region === "" ? t("ds2.regionRequired") : undefined}>
            <ChoiceField value={region} onValueChange={setRegion} options={regions} label={t("ds2.region")} placeholder={t("ds2.chooseRegion")} searchLabel={t("ds2.searchRegions")} noMatches={noMatches} />
          </FormField>
          <FormField label={t("ds2.country")}>
            <ChoiceField value={country} onValueChange={setCountry} options={countries} label={t("ds2.country")} placeholder={t("ds2.chooseCountry")} searchLabel={t("ds2.searchCountries")} noMatches={noMatches} />
          </FormField>
          <FormField label={t("ds2.plan")} help={t("ds2.plansDepend")}>
            <ChoiceField value="" onValueChange={() => undefined} options={plans} label={t("ds2.plan")} placeholder={t("ds2.choosePlan")} disabled disabledHint={t("ds2.chooseProviderFirst")} />
          </FormField>
        </div>
      </Block>

      <Block title={t("ds2.badgesTitle")} note={t("ds2.badgesNote")}>
        <div className="flex flex-wrap items-center gap-2.5">
          <StatusBadge tone="ok" dot>{t("ds2.healthy")}</StatusBadge>
          <StatusBadge tone="warn" dot>{t("ds2.attention")}</StatusBadge>
          <StatusBadge tone="bad" dot>{t("ds2.critical")}</StatusBadge>
          <StatusBadge tone="blue" dot>UAT</StatusBadge>
          <StatusBadge tone="ok" dot>Live</StatusBadge>
          <StatusBadge>{t("ds2.followUp")}</StatusBadge>
          <StatusBadge>{t("ds2.onboarding")}</StatusBadge>
          <StatusBadge mono>v1.3.1</StatusBadge>
          <StatusBadge locked>{t("ds2.locked")}</StatusBadge>
        </div>
        <div className="grid max-w-3xl grid-cols-1 gap-7 md:grid-cols-2">
          <Labelled label={t("ds2.switch")}>
            <div className="flex flex-wrap gap-6">
              <label className="flex items-center gap-2.5 text-[13px] text-t2"><Switch checked={sound} onCheckedChange={setSound} />{t("ds2.reminderSound")}</label>
              <label className="flex items-center gap-2.5 text-[13px] text-t2"><Switch checked={alerts} onCheckedChange={setAlerts} />{t("ds2.telegram")}</label>
            </div>
          </Labelled>
          <Labelled label={t("ds2.checkbox")}>
            <div className="flex flex-wrap gap-6">
              <label className="flex items-center gap-2 text-[13px] text-t2"><Checkbox checked={keep} onCheckedChange={(v) => setKeep(v === true)} />{t("ds2.keepLoggedIn")}</label>
              <label className="flex items-center gap-2 text-[13px] text-t2"><Checkbox checked={copy} onCheckedChange={(v) => setCopy(v === true)} />{t("ds2.sendCopy")}</label>
            </div>
          </Labelled>
        </div>
      </Block>
    </div>
  );
}
