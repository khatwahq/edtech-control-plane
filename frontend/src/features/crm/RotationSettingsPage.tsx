import { RefreshCw } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { fieldErrors } from "@/lib/api/errorMessages";

import { crmErrorText } from "./codes";
import { useGetRotationQuery, useSetRotationMutation } from "./crmApi";

const MIN = 5;
const MAX = 10080;

/**
 * Lead rotation (Settings, `/crm/rotation`; docs/design/crm.md §12). OFF until someone turns it on. One switch and one
 * number: a fresh lead nobody has acted on for that many minutes moves to the next seller, round robin, among everyone who
 * can work leads. The history is kept and a manual assignment stops it. Holders of crm.rotation_settings only.
 */
export function RotationSettingsPage() {
  const current = useGetRotationQuery();
  const [save, saving] = useSetRotationMutation();
  const [enabled, setEnabled] = useState(false);
  const [minutes, setMinutes] = useState("60");
  const [error, setError] = useState<unknown>(null);
  const data = current.currentData;
  useEffect(() => {
    if (data) { setEnabled(data.rotation_enabled); setMinutes(String(data.rotation_minutes)); }
  }, [data]);

  if (current.isError) return <QueryError title="Could not load the rotation settings" error={current.error} retry={current.refetch} />;
  if (!data) return <Spinner />;
  const value = Number.parseInt(minutes, 10);
  const valid = Number.isInteger(value) && value >= MIN && value <= MAX && String(value) === minutes.trim();
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!data || !valid || saving.isLoading) return;
    setError(null);
    const result = await save({ rotation_enabled: enabled, rotation_minutes: value, version: data.version });
    if (result.error) { setError(result.error); return; }
    toast.success(enabled ? "Rotation is on." : "Rotation is off.");
  }

  return (
    <form onSubmit={submit} className="max-w-xl space-y-6" aria-label="Lead rotation">
      <div className="flex items-center gap-3">
        <RefreshCw className="h-5 w-5 text-primary" aria-hidden="true" />
        <h3 className="text-xl font-medium">Lead rotation</h3>
      </div>
      <p className="text-sm text-gray-600">
        When it is on, a fresh lead that nobody has called or written to for the minutes below moves to the next seller.
        The sellers take turns, everyone who can work leads is in the team, and a lead you assign by hand stays where you put it.
        Every move is kept in the lead's history.
      </p>
      <div className="flex items-center gap-3">
        <Switch id="rotation-on" checked={enabled} onCheckedChange={setEnabled} aria-label="Rotate untouched fresh leads" />
        <label htmlFor="rotation-on" className="text-sm font-medium">{enabled ? "On: untouched fresh leads move on" : "Off: leads stay where they are"}</label>
      </div>
      <Field label="Minutes before a lead moves on" hint={`Between ${MIN} minutes and ${MAX} minutes (a week). For example 60 is one hour.`}>
        <Input type="number" inputMode="numeric" min={MIN} max={MAX} value={minutes} onChange={(event) => setMinutes(event.target.value)} />
      </Field>
      {fields.rotation_minutes && <FormError message={fields.rotation_minutes[0]} />}
      {!valid && <FormError message={`Enter a whole number from ${MIN} to ${MAX}.`} />}
      <FormError message={error && !fields.rotation_minutes ? crmErrorText(error) : null} />
      <Button type="submit" disabled={!valid || saving.isLoading}>Save</Button>
    </form>
  );
}
