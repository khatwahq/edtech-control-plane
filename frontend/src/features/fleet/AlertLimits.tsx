import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { describeApiError } from "@/lib/api/errorMessages";

import type { Server } from "./fleetApi";
import {
  type LimitRule,
  type LimitValues,
  useClearServerLimitMutation,
  useGetServerLimitsQuery,
  useSetFleetLimitMutation,
  useSetServerLimitMutation,
} from "./limitsApi";

const DRIFT_LABELS: Record<string, string> = { vcpu: "vCPU", ram_mb: "RAM (MB)", disk_gb: "Disk (GB)" };

function show(value: number | null, unit: string): string {
  if (value === null) return "—";
  return unit === "%" ? `${value} %` : unit === "ms" ? `${value} ms` : unit === "s" ? `${value} s` : unit === "days" ? `${value} days` : String(value);
}

function range(bounds: [number, number] | null): string {
  return bounds ? `${bounds[0]} to ${bounds[1]}` : "fixed";
}

/** Text inputs for the three numbers; empty stays null only where the rule has no such level. */
function toNumber(text: string): number | null {
  return text.trim() === "" ? null : Number(text);
}

function LimitDialog({ server, rule, onClose }: { server: Server; rule: LimitRule; onClose: () => void }) {
  const start: LimitValues = rule.effective;
  const [warning, setWarning] = useState(start.warning === null ? "" : String(start.warning));
  const [critical, setCritical] = useState(start.critical === null ? "" : String(start.critical));
  const [sustained, setSustained] = useState(String(start.sustained));
  const [error, setError] = useState<unknown>(null);
  const [setServer, savingServer] = useSetServerLimitMutation();
  const [setFleet, savingFleet] = useSetFleetLimitMutation();
  const [clear, clearing] = useClearServerLimitMutation();
  const busy = savingServer.isLoading || savingFleet.isLoading || clearing.isLoading;
  const values = { warning: toNumber(warning), critical: toNumber(critical), sustained: Number(sustained) };

  async function save(event: FormEvent, scope: "server" | "fleet") {
    event.preventDefault();
    setError(null);
    const result = scope === "server"
      ? await setServer({ serverId: server.id, key: rule.key, ...values, version: rule.override?.version ?? 0 })
      : await setFleet({ key: rule.key, ...values, version: rule.fleet?.version ?? 0 });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success(scope === "server" ? "Limit saved for this server." : "Limit saved for every server without its own.");
    onClose();
  }

  async function removeOverride() {
    if (!rule.override) return;
    setError(null);
    const result = await clear({ serverId: server.id, key: rule.key, version: rule.override.version });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success("This server uses the fleet value again.");
    onClose();
  }

  return (
    <DialogContent className="sm:max-w-[525px]">
      <DialogHeader><DialogTitle>{rule.label} limits</DialogTitle></DialogHeader>
      <DialogDescription>
        {rule.lower_is_worse ? "Lower is worse. " : ""}Each value moves only inside its bounds; a limit can be changed,
        never removed. Changes are recorded in the audit log.
      </DialogDescription>
      <form onSubmit={(event) => save(event, "server")} className="grid gap-4">
        <Field label={`Warning (${rule.unit})`} hint={`Allowed: ${range(rule.bounds.warning)}`}>
          <Input inputMode="decimal" disabled={!rule.bounds.warning} value={warning} onChange={(event) => setWarning(event.target.value)} />
        </Field>
        <Field label={`Critical (${rule.unit})`} hint={`Allowed: ${range(rule.bounds.critical)}`}>
          <Input inputMode="decimal" disabled={!rule.bounds.critical} value={critical} onChange={(event) => setCritical(event.target.value)} />
        </Field>
        <Field label="Sustained for (seconds)" hint={`Allowed: ${range(rule.bounds.sustained)}`}>
          <Input inputMode="numeric" disabled={!rule.bounds.sustained} value={sustained} onChange={(event) => setSustained(event.target.value)} />
        </Field>
        <FormError message={error ? describeApiError(error) : null} />
        <DialogFooter className="flex flex-wrap gap-2">
          {rule.override && <Button type="button" variant="outline" disabled={busy} onClick={removeOverride}>Use the fleet value</Button>}
          <Button type="button" variant="outline" disabled={busy} onClick={(event) => save(event, "fleet")}>Save for every server</Button>
          <Button type="submit" disabled={busy}>Save for this server</Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}

/**
 * The alert limits of a server's rules on report data (observability O3): the values in force, where they come from,
 * the last level each rule saw (muted in maintenance), and the drift between the entered and reported inventory.
 * Holders of monitoring.limits change a rule for this server or for the fleet. O4 moves this into the status page.
 */
export function AlertLimits({ server, canEdit }: { server: Server; canEdit: boolean }) {
  const { data, isLoading, isError } = useGetServerLimitsQuery(server.id);
  const [editing, setEditing] = useState<LimitRule | null>(null);
  const drift = Object.entries(data?.drift ?? {});

  return (
    <section aria-labelledby="limits-heading" className="space-y-3 border-t border-border pt-4">
      <h3 id="limits-heading" className="text-base font-semibold text-gray-900">Alert limits</h3>
      {isLoading && <p className="text-sm text-gray-500">Loading…</p>}
      {isError && <p className="text-sm text-gray-500">The alert limits could not be loaded.</p>}
      {drift.length > 0 && (
        <p className="text-sm text-amber-700" aria-label="Inventory drift">
          Reported inventory differs from the record: {drift.map(([name, mark]) => `${DRIFT_LABELS[name] ?? name} ${mark.entered} recorded, ${mark.reported} reported`).join("; ")}.
        </p>
      )}
      {data && (
        <table className="w-full text-sm" aria-label="Alert limits">
          <thead>
            <tr className="text-left text-gray-500">
              <th className="py-1 font-medium">Rule</th>
              <th className="py-1 font-medium">Warning</th>
              <th className="py-1 font-medium">Critical</th>
              <th className="py-1 font-medium">Now</th>
              <th className="py-1" />
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {data.results.map((rule) => {
              const state = data.states[rule.key];
              const source = rule.override ? "this server" : rule.fleet ? "fleet" : "default";
              return (
                <tr key={rule.key}>
                  <td className="py-1">{rule.label} <span className="text-xs text-gray-500">({source})</span></td>
                  <td className="py-1">{show(rule.effective.warning, rule.unit)}</td>
                  <td className="py-1">{show(rule.effective.critical, rule.unit)}</td>
                  <td className="py-1">{state?.level ?? "—"}{state?.muted ? " (muted)" : ""}</td>
                  <td className="py-1 text-right">
                    {canEdit && rule.editable && (
                      <Button type="button" variant="outline" size="sm" onClick={() => setEditing(rule)} aria-label={`Change ${rule.label}`}>Change</Button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <Dialog open={editing !== null} onOpenChange={(open) => { if (!open) setEditing(null); }}>
        {editing && <LimitDialog server={server} rule={editing} onClose={() => setEditing(null)} />}
      </Dialog>
    </section>
  );
}
