import { Info } from "lucide-react";
import { type FormEvent, useMemo, useRef, useState } from "react";
import { toast } from "sonner";

import { CrmDataTable, type ColumnDef } from "@/components/crm/CrmDataTable";
import { ListToolbar } from "@/components/crm/ListToolbar";
import { PageHeader } from "@/components/crm/PageHeader";
import { StatusPills } from "@/components/crm/StatusPills";
import { ViewButton } from "@/components/crm/ViewButton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { RelativeTime } from "@/components/ui/when";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { useUrlFilter } from "@/lib/useUrlFilters";

import { FeatureBadges, FeaturePicker } from "./FeaturePicker";
import { featureLabel, missingRequirements } from "./featureRules";
import {
  type Package,
  type PackageScope,
  useArchivePackageMutation,
  useCreatePackageMutation,
  useEditPackageMutation,
  useGetCatalogQuery,
  useGetPackageQuery,
  useGetPackagesQuery,
} from "./packagesApi";

const TABS: { value: PackageScope; name: string }[] = [
  { value: "false", name: "Active" },
  { value: "true", name: "Archived" },
];

interface Draft {
  name: string;
  description: string;
  features: string[];
}

const draftOf = (item?: Package): Draft => ({
  name: item?.name ?? "",
  description: item?.description ?? "",
  features: item?.features ?? [],
});

// The list's headers are centred (the CRM's sort buttons): a short value sits centred under its header, never at the
// column's left edge, where it would read as part of the column before.
const CENTRED = "text-center";
const CENTRED_NUMBER = "text-center tabular-nums";

const same = (a: string[], b: string[]) => a.length === b.length && a.every((key, index) => key === b[index]);

/**
 * Create or edit a package. An edit names the version it was opened on; when someone else saved first (409
 * stale_version), the fields this person changed are kept and the others are taken from the current package, and
 * saving again is a new decision on the new version.
 */
function PackageForm({ item, onDone }: { item?: Package; onDone: () => void }) {
  const catalog = useGetCatalogQuery();
  const [base, setBase] = useState(item);
  const [opened, setOpened] = useState(() => draftOf(item));
  const [draft, setDraft] = useState(opened);
  const [create, creating] = useCreatePackageMutation();
  const [edit, editing] = useEditPackageMutation();
  const busy = creating.isLoading || editing.isLoading;
  const [error, setError] = useState<unknown>(null);
  const fields = fieldErrors(error);
  const features = catalog.currentData?.features ?? [];
  const changes: Partial<Draft> = {
    ...(draft.name !== opened.name ? { name: draft.name } : {}),
    ...(draft.description !== opened.description ? { description: draft.description } : {}),
    ...(!same(draft.features, opened.features) ? { features: draft.features } : {}),
  };
  const missing = missingRequirements(features, draft.features);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    // The server answers 403 step_up_required (purpose features.manage): the step-up dialog asks for a fresh code and
    // the request is sent once more. Nothing of the code is kept here.
    const result = base
      ? await edit({ id: base.id, version: base.version, ...changes })
      : await create({ name: draft.name, description: draft.description, features: draft.features });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<Package>(result.error);
      if (current) {
        const theirs = draftOf(current);
        setDraft({
          name: "name" in changes ? draft.name : theirs.name,
          description: "description" in changes ? draft.description : theirs.description,
          features: "features" in changes ? draft.features : theirs.features,
        });
        setOpened(theirs);
        setBase(current);
      }
      return;
    }
    toast.success(base ? "Package saved. No client was changed." : "Package created.");
    onDone();
  }

  if (catalog.error) return <QueryError title="Could not load the feature catalog" error={catalog.error} retry={catalog.refetch} />;
  if (!catalog.currentData) return <Spinner />;
  return (
    <form onSubmit={submit} className="grid gap-4">
      <Field label="Name">
        <Input required maxLength={100} value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
      </Field>
      <FormError message={fields.name?.join(" ")} />
      <Field label="Description">
        <Textarea maxLength={500} value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} />
      </Field>
      <FeaturePicker catalog={features} value={draft.features} onChange={(next) => setDraft({ ...draft, features: next })} />
      {base && (
        <p className="text-sm text-muted-foreground">
          Saving makes version {base.version + 1}. No client changes: the clients on this package are listed as being on
          an older version, and each is re-applied by hand.
        </p>
      )}
      <FormError message={error && !fields.name ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={busy || !draft.name.trim() || !draft.features.length || missing.length > 0 || (base && !Object.keys(changes).length)}>
          Confirm and save
        </Button>
      </DialogFooter>
    </form>
  );
}

function PackageDialog({ item, trigger }: { item?: Package; trigger: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[760px] max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>{item ? `Edit ${item.name}` : "New package"}</DialogTitle></DialogHeader>
          <DialogDescription>
            Each change asks for a fresh code from your authenticator app and is recorded in the audit log.
          </DialogDescription>
          <PackageForm item={item} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

function OutdatedClients({ item }: { item: Package }) {
  const rows = item.outdated_clients ?? [];
  return (
    <section aria-labelledby="outdated-heading" className="space-y-2">
      <h3 id="outdated-heading" className="text-sm font-semibold">Clients on an older version</h3>
      <p className="text-xs text-muted-foreground">
        Editing a package changes no client. Re-apply the current version from each client&apos;s Package tab; that too
        is a record only.
      </p>
      {!item.clients_visible && item.outdated > 0 ? (
        <p className="text-sm text-muted-foreground">
          {item.outdated} client(s). Their names are shown only to someone who can also see clients.
        </p>
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">None: every client on this package has its current version.</p>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-muted-foreground">
              <th scope="col" className="py-1.5 font-medium">Client</th>
              <th scope="col" className="py-1.5 font-medium">Chosen version</th>
              <th scope="col" className="py-1.5 font-medium">Chosen</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {rows.map((row) => (
              <tr key={row.client}>
                <td className="py-1.5">{row.name} <span className="text-muted-foreground" dir="ltr">({row.slug})</span></td>
                <td className="py-1.5">version {row.package_version} of {item.version}</td>
                <td className="py-1.5"><RelativeTime value={row.chosen_at} now={new Date()} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function PackageSheet({ id, close, returnFocus }: { id: string; close: () => void; returnFocus: () => void }) {
  const { currentData: item, error, refetch } = useGetPackageQuery(id);
  const catalog = useGetCatalogQuery().currentData?.features;
  const [archive] = useArchivePackageMutation();
  return (
    <Sheet open onOpenChange={(open) => { if (!open) close(); }}>
      <SheetContent className="w-full sm:max-w-lg overflow-y-auto" onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus(); }}>
        <SheetHeader className="border-b pb-4 mb-4">
          <SheetTitle className="break-words pe-8">{item?.name ?? "Package"}</SheetTitle>
          <SheetDescription>{item ? `Version ${item.version}` : "Package details"}</SheetDescription>
          {item && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Badge variant={item.archived ? "secondary" : "success"}>{item.archived ? "Archived" : "Active"}</Badge>
              <div className="ms-auto flex flex-wrap gap-2">
                {!item.archived && (
                  <PackageDialog item={item} trigger={<Button type="button" variant="outline" size="sm">Edit</Button>} />
                )}
                {item.archived ? (
                  <ConfirmAction trigger="Restore" title={`Restore ${item.name}?`} confirmLabel="Restore package" success="Package restored."
                    description={<p>The package can be chosen for clients again. You confirm with your authenticator.</p>}
                    version={item.version} run={(version) => archive({ id: item.id, version, restore: true })} />
                ) : (
                  <ConfirmAction trigger="Archive" danger title={`Archive ${item.name}?`} confirmLabel="Archive package" success="Package archived."
                    description={
                      <>
                        <p>An archived package is kept, never deleted, and can be restored. It cannot be chosen for a client.</p>
                        <p>A package that a client is meant to have cannot be archived: choose another one for those clients first.</p>
                      </>
                    }
                    version={item.version} run={(version) => archive({ id: item.id, version })} />
                )}
              </div>
            </div>
          )}
        </SheetHeader>
        {error ? (
          <QueryError title="Could not load this package" error={error} retry={refetch} />
        ) : !item ? (
          <Spinner />
        ) : (
          <div className="space-y-6">
            <dl className="divide-y divide-border text-sm">
              <div className="grid grid-cols-3 gap-2 py-2">
                <dt className="text-muted-foreground">Description</dt>
                <dd className="col-span-2 whitespace-pre-wrap break-words">{item.description || "—"}</dd>
              </div>
              <div className="grid grid-cols-3 gap-2 py-2">
                <dt className="text-muted-foreground">Features</dt>
                <dd className="col-span-2"><FeatureBadges catalog={catalog} features={item.features} /></dd>
              </div>
              <div className="grid grid-cols-3 gap-2 py-2">
                <dt className="text-muted-foreground">Clients</dt>
                <dd className="col-span-2">{item.clients} meant to have it</dd>
              </div>
              <div className="grid grid-cols-3 gap-2 py-2">
                <dt className="text-muted-foreground">Last change</dt>
                <dd className="col-span-2"><RelativeTime value={item.updated_at} now={new Date()} /></dd>
              </div>
            </dl>
            <OutdatedClients item={item} />
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}

/**
 * Feature packages (design/phase-3.md §3.4): named sets of catalog keys, for holders of features.manage. Records only:
 * choosing a package for a client (on the client's Package tab) changes nothing on its server until signing and
 * delivery exist. Nothing here downloads, copies or exports.
 */
export function PackagesPage() {
  const [scope, setScope] = useUrlFilter("archived", "false");
  const [search, setSearch] = useUrlFilter("search", "");
  const [selected, setSelected] = useUrlFilter("package", "");
  const tab: PackageScope = scope === "true" ? "true" : "false";
  const list = useGetPackagesQuery(tab);
  const active = useGetPackagesQuery("false").currentData?.results.length;
  const archived = useGetPackagesQuery("true").currentData?.results.length;
  const catalog = useGetCatalogQuery().currentData?.features;
  const opener = useRef<HTMLButtonElement | null>(null);
  const heading = useRef<HTMLDivElement>(null);
  const open = useRef(setSelected);
  open.current = setSelected;
  const catalogRef = useRef(catalog);
  catalogRef.current = catalog;

  const rows = useMemo(() => {
    const all = list.currentData?.results ?? [];
    const needle = search.trim().toLowerCase();
    return needle ? all.filter((item) => item.name.toLowerCase().includes(needle)) : all;
  }, [list.currentData, search]);

  const columns = useMemo<ColumnDef<Package, unknown>[]>(() => [
    {
      id: "name",
      accessorFn: (item) => item.name,
      meta: { label: "Name" },
      header: "Name",
      cell: ({ row: { original: item } }) => (
        <Button type="button" variant="link" className="h-auto p-0 text-start font-medium whitespace-normal"
          onClick={(event) => { opener.current = event.currentTarget; open.current(item.id); }}>
          {item.name}
        </Button>
      ),
    },
    {
      id: "features",
      accessorFn: (item) => item.features.length,
      meta: { label: "Features", hideable: true },
      header: "Features",
      cell: ({ row: { original: item } }) => (
        <span title={item.features.map((key) => featureLabel(catalogRef.current, key)).join(", ")}>
          {item.features.length} · {item.features.slice(0, 3).map((key) => featureLabel(catalogRef.current, key)).join(", ")}
          {item.features.length > 3 ? ", …" : ""}
        </span>
      ),
    },
    {
      id: "clients",
      accessorFn: (item) => item.clients,
      meta: { label: "Clients", hideable: true, className: CENTRED_NUMBER },
      header: "Clients",
      cell: ({ row: { original: item } }) => item.clients,
    },
    {
      id: "outdated",
      accessorFn: (item) => item.outdated,
      meta: { label: "On an older version", hideable: true, className: CENTRED },
      header: "On an older version",
      cell: ({ row: { original: item } }) =>
        item.outdated ? <Badge variant="gold">{item.outdated} client(s)</Badge> : <span className="text-muted-foreground">None</span>,
    },
    {
      id: "version",
      accessorFn: (item) => item.version,
      meta: { label: "Version", hideable: true, className: CENTRED_NUMBER },
      header: "Version",
      cell: ({ row: { original: item } }) => item.version,
    },
    {
      id: "updated",
      accessorFn: (item) => item.updated_at,
      meta: { label: "Last change", hideable: true, className: CENTRED },
      header: "Last change",
      cell: ({ row: { original: item } }) => <RelativeTime value={item.updated_at} now={new Date()} />,
    },
    {
      id: "actions",
      meta: { label: "Actions", className: CENTRED },
      header: "Actions",
      enableSorting: false,
      cell: ({ row }) => (
        <ViewButton onClick={(event) => { opener.current = event.currentTarget; open.current(row.original.id); }} />
      ),
    },
  ], []);

  return (
    <section className="container min-w-0">
      <div ref={heading} tabIndex={-1}>
        <PageHeader title="Feature packages" />
      </div>
      <div className="mt-4">
        <StatusPills aria-label="Package state" selectedStage={tab} onStageChange={(value) => setScope(value === "true" ? "true" : "false")}
          stages={TABS.map((candidate) => ({ ...candidate, count: candidate.value === "true" ? archived : active }))} />
      </div>
      <div role="note" className="mt-4 flex items-start gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-foreground">
        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-blue-700" />
        <p>
          Choosing a package for a client records what the client is meant to have. Its server changes only when the
          signer has signed that set and the file has been sent, from the client&apos;s Features tab. Editing a package
          changes no client.
        </p>
      </div>
      <div className="flex flex-col h-full">
        <ListToolbar aria-label="Search packages" placeholder="Package name" value={search} onSearch={setSearch} filter={null}
          actions={<PackageDialog trigger={<Button type="button">New package</Button>} />} />
        <CrmDataTable
          label="Feature packages"
          noun="packages"
          data={rows}
          columns={columns}
          getRowId={(item) => item.id}
          loading={!list.currentData && !list.isError}
          fetching={list.isFetching}
          error={list.isError && <QueryError title="Could not load packages" error={list.error} retry={list.refetch} />}
          count={rows.length}
          page={1}
          onPage={() => undefined}
          hasPrevious={false}
          hasNext={false}
        />
      </div>
      {selected && (
        <PackageSheet key={selected} id={selected} close={() => setSelected("")}
          returnFocus={() => (opener.current?.isConnected ? opener.current : heading.current)?.focus()} />
      )}
    </section>
  );
}
