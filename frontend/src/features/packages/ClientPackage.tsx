import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { DialogFooter } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { SelectField } from "@/components/ui/select-field";
import { Textarea } from "@/components/ui/textarea";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { FeatureBadges, FeaturePicker } from "./FeaturePicker";
import {
  type ClientPackage as ClientPackageData,
  useChoosePackageMutation,
  useGetCatalogQuery,
  useGetPackagesQuery,
  useReapplyPackageMutation,
} from "./packagesApi";
import { TakesAway } from "./TakesAway";
import { useRunsNow } from "./useRunsNow";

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
  const now = useRunsNow(clientId);
  const fill = useFilledBoardText();
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving.isLoading || now.checking || !choice) return;
    setError(null);
    const body = choice === CUSTOM ? { features } : { package: choice };
    const result = await choose({ clientId, version, reason, ...body });
    if (result.error) {
      setError(result.error);
      now.recheck();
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
      {choice && <TakesAway now={now} catalog={catalog} features={choice === CUSTOM ? features : packages.find((item) => item.id === choice)?.features} />}
      <Field label={fill("Reason")} hint={fill("Why this client gets this set. It is kept with the choice.")}>
        <Textarea required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={fields.reason?.join(" ")} />
      <FormError message={error && !fields.reason ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving.isLoading || now.checking || !choice || !reason.trim()}>{fill("Confirm and record")}</Button>
      </DialogFooter>
    </form>
  );
}

export function ReapplyForm({ clientId, data, onDone }: { clientId: string; data: ClientPackageData; onDone: () => void }) {
  const catalog = useGetCatalogQuery().currentData?.features;
  const packages = useGetPackagesQuery("false").currentData?.results;
  const newer = packages?.find((item) => item.id === data.chosen_package?.package?.id)?.features; // what the package has now
  const [reason, setReason] = useState("");
  const [version, setVersion] = useState(data.version);
  const [reapply, saving] = useReapplyPackageMutation();
  const [error, setError] = useState<unknown>(null);
  const now = useRunsNow(clientId);
  const fill = useFilledBoardText();

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving.isLoading || now.checking) return;
    setError(null);
    const result = await reapply({ clientId, version, reason });
    if (result.error) {
      setError(result.error);
      now.recheck();
      const latest = staleVersion(result.error);
      if (latest !== undefined) setVersion(latest);
      return;
    }
    toast.success(fill("Recorded. Nothing was sent to the client's server."));
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <TakesAway now={now} catalog={catalog} features={newer} />
      <Field label={fill("Reason")}>
        <Textarea required maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
      </Field>
      <FormError message={error ? describeApiError(error) : null} />
      <DialogFooter>
        <Button type="submit" disabled={saving.isLoading || now.checking || !reason.trim()}>{fill("Confirm and record")}</Button>
      </DialogFooter>
    </form>
  );
}
