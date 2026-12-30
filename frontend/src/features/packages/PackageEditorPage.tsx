import { ChevronRight, Info } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { toast } from "sonner";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { DateText, Mono } from "@/features/finance/expenses/bits";
import { LoadingLine } from "@/features/finance/expenses/states";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { useT } from "@/i18n";
import { fieldErrors } from "@/lib/api/errorMessages";
import { formatExactIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { featureLabel, missingRequirements } from "./featureRules";
import { PackageArchive } from "./PackageArchive";
import { type Catalog, type CatalogFeature, type Package, useCreatePackageMutation, useEditPackageMutation, useGetCatalogQuery, useGetPackageQuery } from "./packagesApi";
import { UpdateClientsDialog } from "./UpdateClients";
import { packageErrorText } from "./words";

interface Draft {
  name: string;
  description: string;
  features: string[];
}

const same = (a: string[], b: string[]) => a.length === b.length && a.every((key, index) => key === b[index]);

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <h2 className="m-0 text-[15px] font-semibold text-t1">{title}</h2>
      {children}
    </section>
  );
}

/** The headings of the catalog that hold a module a package may name; a module with no known heading comes last. */
function groupsOf(catalog: Catalog): { key: string; label: string; label_ar: string; features: CatalogFeature[] }[] {
  const choosable = catalog.features.filter((feature) => feature.choosable);
  const known = catalog.groups ?? [];
  return [
    ...known.map((group) => ({ ...group, features: choosable.filter((feature) => feature.group === group.key) })),
    { key: "", label: "Modules", label_ar: "المزايا", features: choosable.filter((feature) => !known.some((group) => group.key === feature.group)) },
  ].filter((group) => group.features.length > 0);
}

/**
 * The package editor (Screen 34), and "New package" at /packages/new. An edit names the version it was opened on; when
 * someone else saved first (409 stale_version), the fields this person changed are kept, the others are taken from the
 * current package, and saving again is a new decision on the new version. The server asks for a fresh code.
 */
export function PackageEditorPage() {
  const { id = "" } = useParams();
  const fill = useFilledBoardText();
  const fresh = id === "new";
  const catalog = useGetCatalogQuery();
  const query = useGetPackageQuery(id, { skip: fresh });
  const item = fresh ? undefined : query.currentData;
  const failed = catalog.isError ? catalog : query.isError && !item ? query : null;
  return (
    <SettingsFrame at="/packages" list="packages" title={fill(fresh ? "New package" : item?.archived ? "Archived package" : "Edit package")}
      sub={item && <span dir="auto" className="block max-w-full truncate">{item.name}</span>} action={item && <PackageArchive trigger item={item} />}>
      {failed ? <QueryError title={fill("Could not load this package")} error={failed.error} retry={() => void failed.refetch()} />
        : !catalog.currentData || (!fresh && !item) ? <LoadingLine>{fill("Loading")}</LoadingLine>
          : <Editor key={`${id}-${item?.archived}`} item={item} catalog={catalog.currentData} />}
    </SettingsFrame>
  );
}

function Editor({ item, catalog }: { item?: Package; catalog: Catalog }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const navigate = useNavigate();
  const core = catalog.features.filter((feature) => feature.core && feature.choosable).map((feature) => feature.key);
  const draftOf = (from?: Package): Draft => ({ name: from?.name ?? "", description: from?.description ?? "", features: from?.features ?? core });
  const [base, setBase] = useState(item);
  const [opened, setOpened] = useState(() => draftOf(item));
  const [draft, setDraft] = useState(opened);
  const [everyone, setEveryone] = useState<"all" | "new">("all");
  const [updating, setUpdating] = useState(false);
  const [details, setDetails] = useState(false);
  const [create, creating] = useCreatePackageMutation();
  const [edit, editing] = useEditPackageMutation();
  const [error, setError] = useState<unknown>(null);
  const busy = creating.isLoading || editing.isLoading;
  const locked = Boolean(item?.archived);
  const changes: Partial<Draft> = {
    ...(draft.name !== opened.name ? { name: draft.name } : {}),
    ...(draft.description !== opened.description ? { description: draft.description } : {}),
    ...(!same(draft.features, opened.features) ? { features: draft.features } : {}),
  };
  const added = draft.features.filter((key) => !opened.features.includes(key));
  const removed = opened.features.filter((key) => !draft.features.includes(key));
  const missing = missingRequirements(catalog.features, draft.features);
  const clients = item?.clients ?? 0;
  const ready = !busy && !locked && Boolean(draft.name.trim()) && draft.features.length > 0 && !missing.length && (!base || Object.keys(changes).length > 0);
  const fields = fieldErrors(error);
  const label = (key: string) => fill(featureLabel(catalog.features, key));
  const list = (keys: string[]) => keys.map(label).join(language === "ar" ? "، " : ", ");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready) return;
    setError(null);
    const result = base ? await edit({ id: base.id, version: base.version, ...changes }) : await create({ name: draft.name.trim(), description: draft.description, features: draft.features });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<Package>(result.error);
      if (current) {
        const theirs = draftOf(current);
        // of the modules, only those this person switched are carried onto the other person's set
        const features = catalog.features.map((one) => one.key)
          .filter((key) => (added.includes(key) || (theirs.features.includes(key) && !removed.includes(key))));
        setDraft({ ...theirs, ...changes, features });
        setOpened(theirs);
        setBase(current);
      }
      return;
    }
    toast.success(fill(base ? "Package saved." : "Package created."));
    if (!base) return navigate(`/packages/${encodeURIComponent(result.data.id)}`, { replace: true });
    const saved = draftOf(result.data);
    setBase(result.data);
    setOpened(saved);
    setDraft(saved);
    if (everyone === "all" && clients > 0) setUpdating(true);
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-1 items-start gap-6 min-[1100px]:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex min-w-0 flex-col gap-5">
        <Card title={fill("Name and description")}>
          <Field label={fill("Name · section")}><Input required maxLength={100} disabled={locked} dir="auto" value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} /></Field>
          <FormError message={fields.name?.map((text) => fill(text)).join(" ")} />
          <Field label={fill("Description · section")}><Textarea maxLength={500} rows={2} disabled={locked} dir="auto" value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} /></Field>
        </Card>
        {groupsOf(catalog).map((group) => (
          <Card key={group.key} title={language === "ar" ? group.label_ar : group.label}>
            <div className="flex flex-col">
              {group.features.map((feature, index) => {
                const on = draft.features.includes(feature.key);
                return (
                  <div key={feature.key} className={cn("flex items-center gap-3 py-2.5", index > 0 && "border-t border-line", index === 0 && "pt-0", index === group.features.length - 1 && "pb-0")}>
                    <Switch checked={on} disabled={locked || (feature.core && on)} aria-label={fill(feature.label)} aria-describedby={`module-${feature.key}`}
                      onCheckedChange={(next) => setDraft({ ...draft, features: catalog.features.map((one) => one.key).filter((key) => (key === feature.key ? next : draft.features.includes(key))) })} />
                    <span id={`module-${feature.key}`} className="flex min-w-0 flex-1 flex-col gap-0.5">
                      <span className="text-[13.5px] font-medium text-t1 ar:text-[14px]">{fill(feature.label)}</span>
                      <span className="text-[12px] leading-[1.6] text-t3 ar:text-[12.5px]">{fill(feature.description)}{feature.requires.length > 0 && <> {fill("Needs: {names}.", { names: list(feature.requires) })}</>}</span>
                    </span>
                    {feature.core && <StatusBadge>{fill("Core")}</StatusBadge>}
                  </div>
                );
              })}
            </div>
          </Card>
        ))}
      </div>
      <div className="flex min-w-0 flex-col gap-5">
        <Card title={fill("Who gets this")}>
          <dl className="m-0 flex flex-col">
            <Row term={fill("Package")}><span dir="auto" className="block w-fit max-w-full truncate font-semibold">{draft.name || "—"}</span></Row>
            <Row term={fill("Modules")}><Mono>{base && opened.features.length !== draft.features.length ? `${opened.features.length} → ${draft.features.length}` : draft.features.length}</Mono></Row>
            {base && <Row term={fill("Clients using it")}><Mono>{clients}</Mono></Row>}
          </dl>
          {base && added.length > 0 && <p className="m-0 text-[12.5px] leading-[1.6] text-t2">{fill("Added: {names}", { names: list(added) })}</p>}
          {base && removed.length > 0 && <p className="m-0 text-[12.5px] leading-[1.6] text-t2">{fill("Removed: {names}", { names: list(removed) })}</p>}
          {!locked && !draft.features.length && <p role="note" className="m-0 text-[12.5px] leading-[1.6] text-warn-text">{fill("Choose at least one module.")}</p>}
          {missing.length > 0 && <p role="alert" className="m-0 text-[12.5px] leading-[1.6] text-bad">{fill("Some modules need others that are off:")} {list(missing)}.</p>}
          {!locked && clients > 0 && (
            <SegmentedControl label={fill("Who gets this")} value={everyone} onValueChange={(value) => setEveryone(value as "all" | "new")} className="w-full"
              options={[{ value: "all", label: fill("Clients now too") }, { value: "new", label: fill("New clients only") }]} />
          )}
          <FormError message={error && !fields.name ? fill(packageErrorText(error)) : null} />
          {!locked && <Button type="submit" loading={busy} disabled={!ready} className="w-full">{fill(!base ? "Create the package" : clients > 0 && everyone === "all" ? "Save and choose clients" : "Save · section")}</Button>}
          <p role="note" className="m-0 flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-[13px] leading-[1.65] text-t2">
            <Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 flex-none text-t3" />
            {fill(locked ? "An archived package cannot change. Restore it first." : clients > 0 && everyone === "all" ? "Saving changes no client by itself. After it, you update each client you want, one by one." : "Saving changes no client. It asks for a new code from your authenticator app.")}
          </p>
        </Card>
        {base && (
          <section aria-label={fill("Technical details")} className="rounded-xl border border-line">
            <Button variant="bare" size="bare" aria-expanded={details} onClick={() => setDetails(!details)} className="flex w-full items-center justify-start gap-2.5 whitespace-normal rounded-xl px-4 py-3 text-start">
              <ChevronRight aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5 flex-none text-t3", details ? "rotate-90" : "rtl:-scale-x-100")} />
              <span className="flex-none text-[13.5px] font-medium text-t1 ar:text-[14px]">{fill("Technical details")}</span>
              <span className="ms-auto text-end text-[12.5px] font-normal text-t3">{fill("Package version")}</span>
            </Button>
            {details && (
              <dl className="m-0 flex flex-col border-t border-line px-4 py-1.5">
                <Row term={fill("Version")}><Mono>{base.version}</Mono></Row>
                <Row term={fill("Last change")}><DateText>{formatExactIn(base.updated_at, language)}</DateText></Row>
                <Row term={fill("On an older version")}><Mono>{item?.outdated ?? 0}</Mono></Row>
              </dl>
            )}
          </section>
        )}
        {base && !locked && (item?.outdated ?? 0) > 0 && <Button type="button" variant="secondary" className="w-full" onClick={() => setUpdating(true)}>{fill("Update the clients on an older version")}</Button>}
      </div>
      {updating && base && <UpdateClientsDialog id={base.id} onClose={() => setUpdating(false)} />}
    </form>
  );
}

function Row({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="grid min-h-[39px] grid-cols-[116px_minmax(0,1fr)] items-center gap-3 border-b border-line py-2 last:border-0">
      <dt className="text-[13px] text-t3">{term}</dt>
      <dd className="m-0 min-w-0 text-[13.5px] font-medium text-t1">{children}</dd>
    </div>
  );
}
