import { SlidersHorizontal } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { describeApiError } from "@/lib/api/errorMessages";

import { Section, ValueBadge } from "./parts";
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

function LimitDialog({ serverId, rule, onClose }: { serverId: string; rule: LimitRule; onClose: () => void }) {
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
      ? await setServer({ serverId, key: rule.key, ...values, version: rule.override_version ?? 0 })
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
    const result = await clear({ serverId, key: rule.key, version: rule.override.version });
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
 * The alert limits of a server's rules on report data (observability O3), on the status page's "Alert limits" tab
 * (O4): the values in force, where they come from, the last level each rule saw (muted in maintenance), and the drift
 * between the entered and reported inventory. Read with a server reader's permission; holders of monitoring.limits
 * change a rule for this server or for the fleet.
 */
export function AlertLimits({ serverId, canEdit }: { serverId: string; canEdit: boolean }) {
  const { data, isLoading, isError } = useGetServerLimitsQuery(serverId);
  const [editing, setEditing] = useState<LimitRule | null>(null);
  const drift = Object.entries(data?.drift ?? {});

  return (
    <Section id="limits-heading" icon={SlidersHorizontal} title="Alert limits"
      subtitle={canEdit ? "Each limit moves only inside its hard bounds; changes are versioned and audited." : "Read only: changing a limit needs monitoring.limits."}>
      {isLoading && <p className="px-5 py-4 text-sm text-ui-ink-muted">Loading…</p>}
      {isError && <p className="px-5 py-4 text-sm text-ui-ink-muted">The alert limits could not be loaded.</p>}
      {drift.length > 0 && (
        <p className="mx-5 mt-4 rounded-xl border border-ui-line bg-ui-warn-bg p-3 text-sm text-ui-warn" aria-label="Inventory drift">
          Reported inventory differs from the record: {drift.map(([name, mark]) => `${DRIFT_LABELS[name] ?? name} ${mark.entered} recorded, ${mark.reported} reported`).join("; ")}.
        </p>
      )}
      {data && (
        <div className="overflow-x-auto">
          <Table aria-label="Alert limits">
            <TableHeader className="bg-ui-sunken">
              <TableRow>
                <TableHead scope="col">Rule</TableHead>
                <TableHead scope="col">Warning</TableHead>
                <TableHead scope="col">Critical</TableHead>
                <TableHead scope="col">Sustained</TableHead>
                <TableHead scope="col">Now</TableHead>
                <TableHead scope="col"><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.results.map((rule) => {
                const state = data.states[rule.key];
                const source = rule.override ? "this server" : rule.fleet ? "fleet" : "default";
                const badge = !state?.level ? null : state.muted ? "muted" : state.level === "ok" ? "healthy" : state.level;
                return (
                  <TableRow key={rule.key}>
                    <TableCell className="whitespace-normal">
                      <span className="font-medium text-ui-ink">{rule.label}</span>{" "}
                      <span className="text-xs text-ui-ink-muted">({source}{rule.editable ? "" : ", fixed"})</span>
                    </TableCell>
                    <TableCell className="tabular-nums">{show(rule.effective.warning, rule.unit)}</TableCell>
                    <TableCell className="tabular-nums">{show(rule.effective.critical, rule.unit)}</TableCell>
                    <TableCell className="tabular-nums">{rule.effective.sustained ? `${rule.effective.sustained} s` : "—"}</TableCell>
                    <TableCell>
                      {badge ? <ValueBadge badge={badge} /> : "—"}
                      <span className="sr-only">{state?.level ?? "no value"}{state?.muted ? " (muted)" : ""}</span>
                    </TableCell>
                    <TableCell className="text-right">
                      {canEdit && rule.editable && (
                        <Button type="button" variant="outline" size="sm" onClick={() => setEditing(rule)} aria-label={`Change ${rule.label}`}>Change</Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
      <Dialog open={editing !== null} onOpenChange={(open) => { if (!open) setEditing(null); }}>
        {editing && <LimitDialog serverId={serverId} rule={editing} onClose={() => setEditing(null)} />}
      </Dialog>
    </Section>
  );
}
