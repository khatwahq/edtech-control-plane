import { Lock } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";
import { Link } from "react-router";

import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { LabeledSelect, type SelectOption } from "@/components/ui/select-field";
import { type CatalogEntry, useGetCatalogsQuery } from "@/features/catalogs/catalogsApi";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { Draft } from "./versionedDraft";

/** Read again when the form opens and when the person comes back from Settings, so an entry just added is offered. */
const FRESH = { refetchOnFocus: true, refetchOnMountOrArgChange: true };

/** The one system the platform supports, until Settings keeps a list of OS images (Smart forms board). */
export const FIXED_OS = "Ubuntu 24.04 LTS";
const SPECS = ["vcpu", "ram_mb", "disk_gb"] as const;

const same = (one: string, two: string) => one.trim().toLowerCase() === two.trim().toLowerCase();
const named = (entries: CatalogEntry[], name: string) => entries.find((entry) => same(entry.name, name));
const preferred = (entries: CatalogEntry[]) => entries.find((entry) => entry.is_default && entry.is_active);

interface Props {
  draft: Draft;
  set: (name: string) => (event: { target: { value: string } }) => void;
  errorOf: (name: string) => string | undefined;
}

/**
 * The names a list offers: its shown entries, and the server's own value when the list does not have it (a server keeps
 * the name it was recorded with). Nothing new can be typed here: entries are added in Settings only.
 */
function options(entries: CatalogEntry[], value: string, none: string, describe?: (entry: CatalogEntry) => string): SelectOption[] {
  const offered = entries.filter((entry) => entry.is_active || same(entry.name, value));
  return [
    { value: "", label: none },
    ...offered.map((entry) => ({ value: same(entry.name, value) ? value : entry.name, label: describe?.(entry) ?? entry.name })),
    ...(value && !named(offered, value) ? [{ value, label: value }] : []),
  ];
}

/** Opens beside the form, so what is typed here stays. */
function ManageLink({ list, children }: { list: string; children: ReactNode }) {
  return <Link to={`/catalogs?list=${list}`} target="_blank" className="w-fit text-[12px] text-t3 underline underline-offset-2 hover:text-t1">{children}</Link>;
}

/**
 * Provider, plan and region picked from Settings → Catalogs, and vCPU, RAM and disk filled by the plan. The inputs for
 * the three sizes come back only where no plan can say them: a plan the catalog does not have, or no plans at all. When
 * the catalogs cannot be read, the form falls back to typing, so a server can still be recorded.
 */
export function ServerPlanFields({ draft, set, errorOf, creating, provider_ref, sizes }: Props & {
  creating: boolean;
  provider_ref: ReactNode;
  /** The three typed size inputs, used where no plan says the sizes. */
  sizes: ReactNode;
}) {
  const tx = useBoardText();
  const catalogs = useGetCatalogsQuery(undefined, FRESH);
  const data = catalogs.currentData;
  const providers = data?.providers ?? [];
  const provider = named(providers, draft.provider ?? "");
  const plans = provider ? (data?.plans ?? []).filter((entry) => entry.provider === provider.id) : [];
  const regions = provider ? (data?.regions ?? []).filter((entry) => entry.provider === provider.id) : [];
  const plan = named(plans, draft.plan ?? "");

  function choosePlan(next: CatalogEntry | undefined, name: string) {
    set("plan")({ target: { value: name } });
    // the sizes a plan filled leave with it
    if (next) SPECS.forEach((key) => set(key)({ target: { value: String(next[key] ?? "") } }));
    else if (plan) SPECS.forEach((key) => set(key)({ target: { value: "" } }));
  }
  function chooseProvider(name: string) {
    const next = named(providers, name);
    set("provider")({ target: { value: name } });
    const ofNext = (list: CatalogEntry[] = []) => list.filter((entry) => entry.provider === next?.id);
    if (draft.plan) choosePlan(undefined, "");
    set("region")({ target: { value: "" } });
    if (!creating) return;
    const first = preferred(ofNext(data?.plans));
    if (first) choosePlan(first, first.name);
    set("region")({ target: { value: preferred(ofNext(data?.regions))?.name ?? "" } });
  }

  // a new server starts on the default provider, with its default plan and region
  const started = useRef(false);
  useEffect(() => {
    if (!creating || !data || started.current) return;
    started.current = true;
    const first = preferred(data.providers);
    if (first && !draft.provider) chooseProvider(first.name);
  });

  if (catalogs.isError && !data) {
    return (
      <>
        <div className="grid items-start gap-x-3.5 gap-y-[18px] sm:grid-cols-2">
          <Field label={tx("Provider")} error={errorOf("provider")}><Input value={draft.provider} maxLength={100} onChange={set("provider")} /></Field>
          {provider_ref}
          <Field label={tx("Plan")} error={errorOf("plan")}><Input value={draft.plan} maxLength={100} onChange={set("plan")} /></Field>
          <Field label={tx("Region")} error={errorOf("region")}><Input value={draft.region} maxLength={100} onChange={set("region")} /></Field>
        </div>
        <p role="note" className="m-0 text-[12px] text-t3">{tx("The lists could not be loaded, so these are typed.")}</p>
        {sizes}
      </>
    );
  }
  const describe = (entry: CatalogEntry) => `\u2068${[entry.name, entry.vcpu && `${entry.vcpu} vCPU`, entry.ram_mb && `${entry.ram_mb / 1024} GB`, entry.disk_gb && `${entry.disk_gb} GB`].filter(Boolean).join(" · ")}\u2069`;
  /** Recorded, but not in Settings: it stays, and has no plans or regions to pick from. */
  const unlisted = !!data && !!draft.provider && !provider;
  const custom = !!draft.plan && !plan;
  const typed = custom || (!!plan && SPECS.some((key) => !plan[key])) || (!plan && (!plans.length || SPECS.some((key) => draft[key])));
  return (
    <>
      <div className="grid items-start gap-x-3.5 gap-y-[18px] sm:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-1.5">
          <LabeledSelect label={tx("Provider")} error={errorOf("provider")} value={draft.provider ?? ""} onValueChange={chooseProvider}
            hint={unlisted ? tx("This provider is not in Settings, so there are no plans or regions to pick.") : undefined}
            options={options(providers, draft.provider ?? "", tx("Not set"))} />
          {data && !providers.length && <ManageLink list="providers">{tx("Add providers in Settings")}</ManageLink>}
        </div>
        {provider_ref}
        <div className="flex min-w-0 flex-col gap-1.5">
          <LabeledSelect label={tx("Region")} error={errorOf("region")} value={draft.region ?? ""} disabled={!provider && !draft.region}
            hint={!draft.provider ? tx("Choose a provider first.") : undefined}
            onValueChange={(name) => set("region")({ target: { value: name } })}
            options={options(regions, draft.region ?? "", tx("Not set"))} />
          {provider && !regions.length && <ManageLink list="regions">{tx("Add regions in Settings")}</ManageLink>}
        </div>
        <div className="flex min-w-0 flex-col gap-1.5 sm:col-span-2">
          <LabeledSelect label={tx("Plan")} error={errorOf("plan")} value={draft.plan ?? ""} disabled={!provider && !draft.plan}
            hint={!draft.provider ? tx("Choose a provider first.") : undefined}
            onValueChange={(name) => choosePlan(named(plans, name), name)}
            options={options(plans, draft.plan ?? "", tx("Not set"), describe)} />
          {provider && !plans.length && <ManageLink list="plans">{tx("Add plans in Settings")}</ManageLink>}
        </div>
      </div>
      {typed ? sizes : plan ? (
        // what the form can know, it states: never a greyed-out input
        <dl className="m-0 grid gap-3.5 rounded-xl bg-soft px-3.5 py-3 sm:grid-cols-3">
          {[[tx("vCPU"), String(draft.vcpu)], [tx("RAM"), `${Number(draft.ram_mb) / 1024} GB`], [tx("Disk"), `${draft.disk_gb} GB`]].map(([label, value]) => (
            <div key={label} className="flex flex-col gap-0.5">
              <dt className="text-[12px] text-t3">{label}</dt>
              <dd className="m-0 font-mono text-[13px] tabular-nums text-t1"><bdi dir="ltr">{value}</bdi></dd>
            </div>
          ))}
        </dl>
      ) : <p className="m-0 text-[12px] text-t3">{tx("The plan fills vCPU, RAM and disk.")}</p>}
    </>
  );
}

/** The operating system: a choice once Settings keeps the list; until then the one supported system, stated. */
export function ServerOsField({ draft, set, errorOf, creating, recorded = "" }: Props & {
  creating: boolean;
  /** The system the server is recorded with now; it moves when someone else changed it meanwhile. */
  recorded?: string;
}) {
  const tx = useBoardText();
  const catalogs = useGetCatalogsQuery(undefined, FRESH);
  const data = catalogs.currentData;
  const images = data?.os_images ?? [];
  const offered = images.some((entry) => entry.is_active);
  // a server recorded with another system, or with none, says so and can be corrected
  const differs = !creating && !same(recorded, FIXED_OS);
  const started = useRef(false);
  useEffect(() => {
    if (!creating || !data || started.current) return;
    started.current = true;
    const first = offered ? preferred(images)?.name : FIXED_OS;
    if (first && !draft.os) set("os")({ target: { value: first } });
  });

  if (catalogs.isError && !data) {
    return <Field label={tx("Operating system")} error={errorOf("os")}><Input value={draft.os} maxLength={100} dir="ltr" onChange={set("os")} /></Field>;
  }
  if (offered || differs) {
    const known = offered ? [] : [...new Set([FIXED_OS, recorded])].filter((name) => name && !same(name, draft.os ?? "")).map((name) => ({ value: name, label: name }));
    return (
      <LabeledSelect label={tx("Operating system")} error={errorOf("os")} value={draft.os ?? ""} onValueChange={(name) => set("os")({ target: { value: name } })}
        options={[...options(images, draft.os ?? "", tx("Not set")), ...known]} />
    );
  }
  return (
    <div className="flex min-w-0 flex-col items-start gap-1.5">
      <span className="text-[12.5px] font-medium text-t2">{tx("Operating system")}</span>
      <span className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-soft px-2.5 text-[13px] text-t1">
        <Lock aria-hidden="true" strokeWidth={1.75} className="size-3 text-t3" /><bdi dir="ltr">{draft.os || FIXED_OS}</bdi>
      </span>
      <p className="m-0 text-[12px] leading-normal text-t3">{tx("The only supported system.")}</p>
    </div>
  );
}
