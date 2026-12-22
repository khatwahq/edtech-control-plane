import { useState, type ReactNode } from "react";
import { ArrowRight, Info, Lock, Plus, Search, Server, Settings2, X } from "lucide-react";

import { Checkbox } from "@/components/ui/checkbox";
import { FormField, TextControl } from "@/components/ui/form-field";
import { SearchableSelect, type ChoiceOption } from "@/components/ui/searchable-select";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { usePreferences } from "@/i18n";
import { cn } from "@/lib/utils";

import { Board, BoardSection, Caption } from "./Board";
import { useBoardText } from "./useBoardText";

const noop = () => undefined;

/** A mono number or hint: Geist Mono, tabular, always left to right. */
function Mono({ children, className }: { children: ReactNode; className?: string }) {
  return <span dir="ltr" className={cn("inline-block whitespace-nowrap font-mono tabular-nums [unicode-bidi:isolate]", className)}>{children}</span>;
}

/** The read-only values a plan fills in: four small figures on a fill, never disabled inputs. */
function PlanFacts({ vcpu, ram, disk, cost, labels }: { vcpu: string; ram: string; disk: string; cost: string; labels: [string, string, string, string] }) {
  const items: [string, string][] = [[labels[0], vcpu], [labels[1], ram], [labels[2], disk], [labels[3], cost]];
  return (
    <div className="grid grid-cols-4 gap-3.5 rounded-lg bg-soft px-3.5 py-[11px]">
      {items.map(([label, value]) => (
        <div key={label} className="flex min-w-0 flex-col items-start gap-[3px]">
          <span className="text-[11.5px] text-t3">{label}</span>
          <Mono className="text-[13.5px] font-medium text-t1">{value}</Mono>
        </div>
      ))}
    </div>
  );
}

function Note({ icon, children, className }: { icon: ReactNode; children: ReactNode; className?: string }) {
  return <div className={cn("flex items-start gap-2.5 text-[13px] leading-[1.65] text-t3", className)}>{icon}<span>{children}</span></div>;
}

/** The "Smart forms" board of the Panel v2 design system (DS-5): the rules, the Create server form and the select states. */
export function SmartFormsBoard() {
  const tx = useBoardText();
  const { theme } = usePreferences();
  const [brand, setBrand] = useState(true);
  const [money, setMoney] = useState(false);
  const [on, setOn] = useState(true);
  const [env, setEnv] = useState("Staging");
  const star = tx("required");
  const plans: ChoiceOption[] = [
    { value: "10", label: "Cloud VPS 10", meta: "4 · 8 GB · 75 GB", isDefault: true },
    { value: "20", label: "Cloud VPS 20", meta: "6 · 12 GB · 100 GB" },
    { value: "30", label: "Cloud VPS 30", meta: "8 · 24 GB · 200 GB" },
  ];
  const planTrigger: ChoiceOption[] = [{ value: "10", label: "Cloud VPS 10", meta: "4 vCPU · 8 GB · 75 GB" }];
  const rules: [string, string][] = [
    ["Pick, do not type.", "Anything with a known set of answers is a select: provider, plan, region, stage, payment method, lead source."],
    ["Auto-fill what can be derived.", "Choosing a plan fills vCPU, RAM, disk and cost. They show as read-only values, never as disabled inputs."],
    ["One allowed value is a badge.", "Ubuntu 24.04 is the only supported system, so it is a locked badge, not a select with one option."],
    ["Free text only for names and notes.", "A name is typed, but we suggest one first so you can usually accept it."],
    ["Options live in Settings.", "Every list comes from Settings → Catalogs, where you can edit it. A select never lets you invent a value on the spot."],
  ];
  const facts = (vcpu: string, ram: string, disk: string, cost: string) => <PlanFacts vcpu={vcpu} ram={ram} disk={disk} cost={cost} labels={[tx("vCPU"), tx("RAM"), tx("Disk"), tx("Cost / month")]} />;
  const ubuntu = <StatusBadge locked>Ubuntu 24.04 LTS</StatusBadge>;
  return (
    <Board eyebrow={tx("KHATWA CONTROL · DESIGN SYSTEM · BRAND V1")} title={tx("Smart forms")} subtitle={tx("Selects, auto-fill and fixed values. Added after approval of the design system.")}
      badge={tx(theme === "dark" ? "English · Dark" : "English · Light")}>
      <BoardSection first title={tx("The rule")} note={tx("Applies to every form in the panel. The Create server form is the model for all of them.")}>
        <div className="grid grid-cols-[minmax(0,1fr)_470px] items-start gap-12">
          <div>
            {rules.map(([title, text], index) => (
              <div key={title} className={cn("flex gap-3.5 py-3.5", index > 0 && "border-t border-line")}>
                <span className="flex size-[22px] shrink-0 items-center justify-center rounded-full bg-blue-tint font-sans text-[11.5px] font-semibold text-primary-text">{index + 1}</span>
                <div>
                  <div className="text-[14px] font-semibold text-t1">{tx(title)}</div>
                  <div className="mt-[3px] text-[13px] leading-[1.65] text-t3">{tx(text)}</div>
                </div>
              </div>
            ))}
          </div>
          <div className="flex flex-col gap-4 rounded-[14px] border border-line bg-surface p-[22px]">
            <div className="text-[15px] font-semibold text-t1">{tx("Create server")}</div>
            <div className="flex flex-col gap-4">
              <div className="grid grid-cols-2 gap-4">
                <FormField label={tx("Provider")} required requiredLabel={star}>
                  <SearchableSelect label={tx("Provider")} value="c" onValueChange={noop} placeholder="" defaultLabel={tx("Default")}
                    leading={<Server aria-hidden="true" strokeWidth={1.75} className="size-3.5 shrink-0 text-t3" />} options={[{ value: "c", label: "Contabo", isDefault: true }]} />
                </FormField>
                <FormField label={tx("Environment")} required requiredLabel={star}>
                  <SearchableSelect label={tx("Environment")} value="s" onValueChange={noop} placeholder="" options={[{ value: "s", label: tx("Staging") }]} />
                </FormField>
              </div>
              <FormField label={tx("Plan")} required requiredLabel={star}>
                <SearchableSelect label={tx("Plan")} value="10" onValueChange={noop} placeholder="" options={planTrigger} />
              </FormField>
              <div className="flex flex-col gap-[7px]">
                {facts("4", "8 GB", "75 GB", "EUR 5.00")}
                <div className="flex items-center gap-1.5 text-[12px] text-t3"><Lock aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Filled from the plan. Read-only here.")}</div>
              </div>
              <FormField label={tx("Region")} required requiredLabel={star}>
                <SearchableSelect label={tx("Region")} value="r" onValueChange={noop} placeholder="" options={[{ value: "r", label: tx("EU · Germany (Nuremberg)") }]} />
              </FormField>
              <div className="grid grid-cols-2 gap-4">
                <div className="flex w-full min-w-0 flex-col gap-1.5">
                  <span className="text-[12.5px] font-medium text-t2">{tx("Operating system")}</span>
                  <div className="flex h-8 items-center">{ubuntu}</div>
                  <div className="text-[12px] leading-normal text-t3">{tx("The only supported system.")}</div>
                </div>
                <FormField label={tx("Server name")} required requiredLabel={star} help={tx("Suggested for you. Letters, numbers and dashes.")}>
                  <TextControl mono defaultValue="bluebird-staging-1" />
                </FormField>
              </div>
            </div>
          </div>
        </div>
      </BoardSection>

      <BoardSection title={tx("Select states")} note={tx("One look, five states. A disabled select always says what it is waiting for.")}>
        <div className="grid grid-cols-3 items-start gap-7">
          <div><Caption>{tx("Empty")}</Caption>
            <FormField label={tx("Provider")}><SearchableSelect label={tx("Provider")} value="" onValueChange={noop} placeholder={tx("Choose a provider")} options={[{ value: "c", label: "Contabo" }]} /></FormField></div>
          <div><Caption>{tx("Waiting on another field")}</Caption>
            <FormField label={tx("Plan")} help={tx("Plans depend on the provider.")}><SearchableSelect label={tx("Plan")} value="" onValueChange={noop} placeholder="" disabled disabledHint={tx("Choose a provider first")} options={plans} /></FormField></div>
          <div className="col-start-3 row-span-2"><Caption>{tx("Open · state")}</Caption>
            <FormField label={tx("Plan")}>
              <SearchableSelect defaultOpen inline plainTrigger label={tx("Plan")} value="10" onValueChange={noop} placeholder="" options={plans} defaultLabel={tx("Default")}
                footer={<span className="inline-flex items-center gap-1.5 text-primary-text"><Settings2 aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Manage plans in Settings")}</span>} />
            </FormField></div>
          <div className="col-start-1 row-start-2"><Caption>{tx("Error")}</Caption>
            <FormField label={tx("Region")} error={tx("Region is required.")}><SearchableSelect label={tx("Region")} value="" onValueChange={noop} invalid placeholder={tx("Choose a region")} options={[{ value: "r", label: "EU" }]} /></FormField></div>
          <div className="col-start-2 row-start-2"><Caption>{tx("Catalog is empty")}</Caption>
            <div className="flex flex-col gap-2 rounded-[10px] border border-dashed border-line-panel p-3.5">
              <div className="text-[13px] text-t2">{tx("No plans for this provider yet.")}</div>
              <span className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-primary-text"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add a plan in Settings")}</span>
            </div></div>
        </div>
      </BoardSection>

      <BoardSection title={tx("Auto-fill and fixed values")} note={tx("What the form can know, it fills. What has only one answer, it states.")}>
        <div className="grid grid-cols-[minmax(0,1fr)_40px_minmax(0,1fr)] items-center gap-4">
          <div><Caption>{tx("1 · You choose")}</Caption>
            <FormField label={tx("Plan")}><SearchableSelect label={tx("Plan")} value="20" onValueChange={noop} placeholder="" options={[{ value: "20", label: "Cloud VPS 20", meta: "6 vCPU · 12 GB" }]} /></FormField></div>
          <div className="flex justify-center text-primary-text"><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-[18px] rtl:rotate-180" /></div>
          <div><Caption>{tx("2 · It fills the rest")}</Caption>{facts("6", "12 GB", "100 GB", "EUR 8.00")}</div>
        </div>
        <Note icon={<Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-[15px] shrink-0" />} className="items-center">{tx("Filled values flash once in blue-tint when they change, so you notice. They are never editable here. To change a plan, edit it in Settings.")}</Note>
        <div className="border-t border-line pt-[26px]">
          <div className="grid grid-cols-2 gap-7">
            <div><Caption>{tx("Only one value allowed")}</Caption>
              <div className="flex w-full min-w-0 flex-col gap-1.5">
                <span className="text-[12.5px] font-medium text-t2">{tx("Operating system")}</span>
                <div className="flex h-8 items-center">{ubuntu}</div>
                <div className="text-[12px] leading-normal text-t3">{tx("The only supported system.")}</div>
              </div></div>
            <div><Caption>{tx("Never do this")}</Caption>
              <div className="opacity-85">
                <FormField label={tx("Operating system")}><TextControl disabled readOnly value="Ubuntu 24.04 LTS" /></FormField>
                <div className="mt-2 flex items-center gap-1.5 text-[12.5px] text-bad"><X aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("A greyed-out input looks broken. Use a badge.")}</div>
              </div></div>
          </div>
        </div>
      </BoardSection>

      <BoardSection title={tx("Which control")} note={tx("The number of options decides the control, so people never wonder.")}>
        <div className="border-b border-line">
          {([
            ["On or off", <Switch key="s" checked={on} onCheckedChange={setOn} aria-label={tx("On or off")} />, "Switch · rule"],
            ["2 to 4 options", <SegmentedControl key="g" label={tx("2 to 4 options")} value={env} onValueChange={setEnv} options={[{ value: "Staging", label: tx("Staging") }, { value: "Production", label: tx("Production") }]} />, "Segmented control"],
            ["5 to 20 options", <SearchableSelect key="p" label={tx("5 to 20 options")} value="g" onValueChange={noop} placeholder="" options={[{ value: "g", label: tx("EU · Germany") }]} />, "Select"],
            ["More than 20", <SearchableSelect key="q" label={tx("More than 20")} value="" onValueChange={noop} placeholder={tx("Search countries")} leading={<Search aria-hidden="true" strokeWidth={1.75} className="size-3.5 shrink-0 text-t3" />} options={[{ value: "e", label: "Egypt" }]} />, "Select with search"],
            ["Several of many", <div key="c" className="flex flex-wrap items-center gap-2">
              <label className="inline-flex items-center gap-2 text-[13px] text-t2"><Checkbox checked={brand} onCheckedChange={(v) => setBrand(v === true)} />{tx("Brand")}</label>
              <label className="inline-flex items-center gap-2 text-[13px] text-t2"><Checkbox checked={money} onCheckedChange={(v) => setMoney(v === true)} />{tx("Money")}</label>
            </div>, "Checkbox list"],
          ] as [string, ReactNode, string][]).map(([label, control, name]) => (
            <div key={label} className="grid min-h-[54px] grid-cols-[180px_minmax(0,1fr)_150px] items-center gap-5 border-t border-line">
              <span className="text-[13px] text-t2">{tx(label)}</span>
              <div>{control}</div>
              <span className="text-[12px] text-t3">{tx(name)}</span>
            </div>
          ))}
        </div>
      </BoardSection>

      <BoardSection title={tx("Where options come from")} note={tx("Settings → Catalogs is the one place to add, rename, hide or set a default. The operating system is fixed by the platform and is not editable.")}>
        <div className="grid grid-cols-[minmax(0,1fr)_56px_minmax(0,1fr)] items-center gap-3">
          <div className="flex flex-col gap-1.5">
            <Caption>{tx("Settings → Catalogs (you edit)")}</Caption>
            {([["Providers", "3"], ["Plans", "9"], ["Regions", "12"], ["Lead sources", "6"], ["Payment methods", "4"]] as const).map(([name, count]) => (
              <div key={name} className="flex h-[34px] items-center gap-2.5 rounded-lg bg-soft px-3 text-[13.5px] text-t1">{tx(name)}<span className="ms-auto"><Mono className="text-[11.5px] text-t3">{count}</Mono></span></div>
            ))}
          </div>
          <div className="flex justify-center text-primary-text"><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-[18px] rtl:rotate-180" /></div>
          <div className="flex flex-col gap-1.5">
            <Caption>{tx("Forms that use them")}</Caption>
            {["Create server", "Onboarding wizard", "New lead", "Record payment"].map((name) => (
              <div key={name} className="flex h-[34px] items-center gap-2.5 rounded-lg border border-line px-3 text-[13.5px] text-t2">{tx(name)}</div>
            ))}
          </div>
        </div>
        <Note icon={<Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-[15px] shrink-0" />}>{tx("Editing a catalog changes new forms only. A server created last month keeps the plan it was created with.")}</Note>
      </BoardSection>
    </Board>
  );
}
