import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DialogFooter } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { SelectField } from "@/components/ui/select-field";
import { Textarea } from "@/components/ui/textarea";
import { ManageListLink } from "@/features/lists/ManageListLink";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

import { FeatureBadges, FeaturePicker } from "./FeaturePicker";
import {
  type ClientPackage as ClientPackageData,
  useChoosePackageMutation,
  useGetCatalogQuery,
  useGetPackagesQuery,
  useReapplyPackageMutation,
} from "./packagesApi";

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
    toast.success("Chosen package recorded. Nothing was delivered.");
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <Field label="Package" manage={<ManageListLink list="packages" />}>
        <SelectField
          value={choice}
          onValueChange={setChoice}
          aria-label="Package"
          options={[
            { value: "", label: "Choose a package", disabled: true },
            ...packages.map((item) => ({ value: item.id, label: `${item.name} (version ${item.version})` })),
            { value: CUSTOM, label: "A custom set" },
          ]}
        />
      </Field>
      {choice === CUSTOM && <FeaturePicker catalog={catalog} value={features} onChange={setFeatures} legend="Custom set" />}
      {choice && choice !== CUSTOM && (
        <FeatureBadges catalog={catalog} features={packages.find((item) => item.id === choice)?.features ?? []} />
      )}
      <Field label="Reason" hint="Why this client gets this set. Kept with the choice; the audit log records only that a reason was given.">
        <Textarea required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={fields.reason?.join(" ")} />
      <FormError message={error && !fields.reason ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving.isLoading || !choice || !reason.trim()}>Confirm and record</Button>
      </DialogFooter>
    </form>
  );
}

export function ReapplyForm({ clientId, data, onDone }: { clientId: string; data: ClientPackageData; onDone: () => void }) {
  const [reason, setReason] = useState("");
  const [version, setVersion] = useState(data.version);
  const [reapply, saving] = useReapplyPackageMutation();
  const [error, setError] = useState<unknown>(null);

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
    toast.success("The package's current version is recorded for this client. Nothing was delivered.");
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <Field label="Reason">
        <Textarea required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={error ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving.isLoading || !reason.trim()}>Confirm and record</Button>
      </DialogFooter>
    </form>
  );
}
