import { Info } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { SelectField } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { RelativeTime } from "@/components/ui/when";
import { fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { FeatureBadges, FeaturePicker } from "./FeaturePicker";
import {
  type ClientPackage as ClientPackageData,
  useChoosePackageMutation,
  useGetCatalogQuery,
  useGetClientPackageQuery,
  useGetPackagesQuery,
  useReapplyPackageMutation,
} from "./packagesApi";
import { packageErrorText } from "./words";

/** The wording that keeps the chosen package from being read as the installed set. */
export const NOT_DELIVERED =
  "This is the package the client is meant to have. Its servers get it only after a features file is signed and delivered.";

export const CUSTOM = "__custom__";

function staleVersion(error: unknown): number | undefined {
  const apiError = error as Partial<ApiError> | undefined;
  return apiError?.code === "stale_version" && typeof apiError.version === "number" ? apiError.version : undefined;
}

export function ChooseForm({ clientId, data, onDone, initial }: {
  clientId: string; data: ClientPackageData; onDone: () => void;
  /** The choice already made on the Features tab: the form opens on it instead of the recorded one. */
  initial?: { choice: string; features: string[] };
}) {
  const catalog = useGetCatalogQuery().currentData?.features ?? [];
  const packages = useGetPackagesQuery("false").currentData?.results ?? [];
  const current = data.chosen_package;
  const [choice, setChoice] = useState(initial?.choice ?? current?.package?.id ?? (current?.custom ? CUSTOM : ""));
  const [features, setFeatures] = useState<string[]>(initial?.features ?? (current?.custom ? current.features : []));
  const [reason, setReason] = useState("");
  // the version this person decided on: a refusal for a newer one shows the error, and the next save is a new decision
  const [version, setVersion] = useState(data.version);
  const [choose, saving] = useChoosePackageMutation();
  const [error, setError] = useState<unknown>(null);
  const fill = useFilledBoardText();
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving.isLoading || !choice) return;
    setError(null);
    const body = choice === CUSTOM ? { features } : { package: choice };
    const result = await choose({ clientId, version, reason, ...body });
    if (result.error) {
      setError(result.error);
      const latest = staleVersion(result.error);
      if (latest !== undefined) setVersion(latest);
      return;
    }
    toast.success(fill("Recorded. Nothing was sent to the client's server."));
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <Field label={fill("Package")}>
        <SelectField
          value={choice}
          onValueChange={setChoice}
          aria-label={fill("Package")}
          options={[
            { value: "", label: fill("Choose a package"), disabled: true },
            ...packages.map((item) => ({ value: item.id, label: fill("{name} (version {version})", { name: item.name, version: item.version }) })),
            { value: CUSTOM, label: fill("A custom set") },
          ]}
        />
      </Field>
      {choice === CUSTOM && <FeaturePicker catalog={catalog} value={features} onChange={setFeatures} legend={fill("Modules")} />}
      {choice && choice !== CUSTOM && (
        <FeatureBadges catalog={catalog} features={packages.find((item) => item.id === choice)?.features ?? []} />
      )}
      <Field label={fill("Reason")} hint={fill("Why this client gets this set. It is kept with the choice.")}>
        <Textarea required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={fields.reason?.join(" ")} />
      <FormError message={error && !fields.reason ? fill(packageErrorText(error)) : null} />
      <DialogFooter>
        <Button type="submit" loading={saving.isLoading} disabled={!choice || !reason.trim()}>{fill("Confirm and record")}</Button>
      </DialogFooter>
    </form>
  );
}

export function ReapplyForm({ clientId, data, onDone }: { clientId: string; data: ClientPackageData; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [version, setVersion] = useState(data.version);
  const [reapply, saving] = useReapplyPackageMutation();
  const [error, setError] = useState<unknown>(null);
  const fill = useFilledBoardText();

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving.isLoading) return;
    setError(null);
    const result = await reapply({ clientId, version, reason });
    if (result.error) {
      setError(result.error);
      const latest = staleVersion(result.error);
      if (latest !== undefined) setVersion(latest);
      return;
    }
    toast.success(fill("Recorded. Nothing was sent to the client's server."));
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      {data.chosen_package?.package && (
        <p className="m-0 text-[13px] leading-[1.65] text-t2">
          {fill("This client has version {old} of {name}. It moves to version {new}.", { old: data.chosen_package.package_version ?? "", name: data.chosen_package.package.name, new: data.chosen_package.package.version })}
        </p>
      )}
      <Field label={fill("Reason")}>
        <Textarea required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={error ? fill(packageErrorText(error)) : null} />
      <DialogFooter>
        <Button type="submit" loading={saving.isLoading} disabled={!reason.trim()}>{fill("Confirm and record")}</Button>
      </DialogFooter>
    </form>
  );
}

/** A dialog with a trigger button; its form mounts fresh each time it opens. */
function FormDialog({ trigger, title, children }: {
  trigger: string;
  title: string;
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const fill = useFilledBoardText();
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button type="button" variant="outline" size="sm">{trigger}</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[680px] max-h-[90vh] overflow-y-auto">
          <DialogHeader><DialogTitle>{title}</DialogTitle></DialogHeader>
          <DialogDescription>
            {fill("Each change asks for a fresh code from your authenticator app and is recorded in the audit log. It is a record only: nothing is signed or sent to the client's server.")}
          </DialogDescription>
          {children(() => setOpen(false))}
        </DialogContent>
      )}
    </Dialog>
  );
}

/**
 * The client sheet's Package tab (features.manage and a client reader): the package, or the custom set, this client
 * is MEANT to have. Never the installed set: what its servers run is on the Features file tab.
 */
export function ClientPackageSection({ clientId, clientName, archived }: { clientId: string; clientName: string; archived: boolean }) {
  const fill = useFilledBoardText();
  const { currentData: data, error, refetch } = useGetClientPackageQuery(clientId);
  const catalog = useGetCatalogQuery().currentData?.features;
  if (error) return <QueryError title={fill("Could not load the chosen package")} error={error} retry={refetch} />;
  if (!data) return <Spinner />;
  const chosen = data.chosen_package;
  return (
    <section aria-labelledby="chosen-package-heading" className="flex flex-col gap-4">
      <h3 id="chosen-package-heading" className="m-0 text-[14px] font-semibold text-t1">{fill("Chosen package")}</h3>
      <div role="note" className="flex items-start gap-2 rounded-xl bg-soft p-3 text-[13px] leading-[1.6] text-t2">
        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-t3" />
        <p className="m-0">{fill(NOT_DELIVERED)}</p>
      </div>
      {chosen ? (
        <dl className="m-0 divide-y divide-line text-[13.5px] text-t1">
          <Row label={fill("Package")}>
            {chosen.package ? (
              <div className="flex flex-col items-start gap-1.5">
                <span className="font-medium">{fill("{name} version {version}", { name: chosen.package.name, version: chosen.package_version ?? "" })}</span>
                {chosen.outdated && <StatusBadge tone="warn" className="h-auto max-w-full whitespace-normal">{fill("Older version: the package is now at version {version}", { version: chosen.package.version })}</StatusBadge>}
                {chosen.package.archived && <StatusBadge>{fill("Package archived")}</StatusBadge>}
              </div>
            ) : <span className="font-medium">{fill("A custom set")}</span>}
          </Row>
          <Row label={fill("Modules chosen")}><FeatureBadges catalog={catalog} features={chosen.features} /></Row>
          <Row label={fill("Reason")}><span dir="auto" className="whitespace-pre-wrap break-words">{chosen.reason}</span></Row>
          <Row label={fill("Chosen")}><RelativeTime value={chosen.chosen_at} now={new Date()} /></Row>
        </dl>
      ) : (
        <p className="m-0 text-[13px] text-t2">{fill("No package has been chosen for this client yet.")}</p>
      )}
      {archived ? (
        <p className="m-0 text-[13px] text-t2">{fill("An archived client's package cannot change.")}</p>
      ) : (
        <div className="flex flex-wrap gap-2">
          <FormDialog trigger={fill(chosen ? "Change package" : "Choose package")} title={fill("Choose the package for {client}", { client: clientName })}>
            {(close) => <ChooseForm clientId={clientId} data={data} onDone={close} />}
          </FormDialog>
          {chosen?.outdated && chosen.package && !chosen.package.archived && (
            <FormDialog trigger={fill("Re-apply version {version}", { version: chosen.package.version })}
              title={fill("Re-apply {name} for {client}", { name: chosen.package.name, client: clientName })}>
              {(close) => <ReapplyForm clientId={clientId} data={data} onDone={close} />}
            </FormDialog>
          )}
        </div>
      )}
    </section>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[116px_minmax(0,1fr)] gap-3 py-2.5">
      <dt className="text-[13px] text-t3">{label}</dt>
      <dd className="m-0 min-w-0">{children}</dd>
    </div>
  );
}
