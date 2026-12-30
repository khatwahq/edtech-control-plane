import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { FieldPair, SheetBody, SheetFooter, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { useT } from "@/i18n";
import { statusName, statusText, statusUnit } from "@/i18n/statusRows";
import { describeApiError } from "@/lib/api/errorMessages";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { CELL, HEAD, Nothing, Section, StatusTable, ValueBadge } from "./parts";
import {
  type LimitRule,
  type LimitValues,
  useClearServerLimitMutation,
  useGetServerLimitsQuery,
  useSetFleetLimitMutation,
  useSetServerLimitMutation,
} from "./limitsApi";

const DRIFT_LABELS: Record<string, string> = { vcpu: "vCPU", ram_mb: "RAM (MB)", disk_gb: "Disk (GB)" };

/** A limit with its unit ("80 %", "300 s", "5 days"), or "—" where the rule has no such level. */
function limitText(value: number | null, unit: string): string {
  if (value === null) return "—";
  return ["%", "ms", "s", "days"].includes(unit) ? `${value} ${unit}` : String(value);
}

/** Arabic digits and the Arabic decimal mark (٧٥٫٥) are kept as 75.5, the only form the server takes. */
const latinNumber = (typed: string) => typed.replace(/[٠-٩۰-۹]/g, (digit) => String(digit.charCodeAt(0) & 0xf)).replace("٫", ".");

/** Text inputs for the three numbers; empty stays null only where the rule has no such level. */
function toNumber(text: string): number | null {
  return text.trim() === "" ? null : Number(text);
}

/**
 * Changes one rule. It saves on the versions the person opened, so a colleague's change is never overwritten unseen:
 * when the server says the limit changed meanwhile, `reload` reads it again, the form says what is saved now and keeps
 * what was typed, and the next save goes on the new version.
 */
function LimitDialog({ serverId, rule: opened, reload, onClose }: { serverId: string; rule: LimitRule; reload: () => Promise<LimitRule | undefined>; onClose: () => void }) {
  const { language } = useT();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [rule, setRule] = useState(opened);
  const [reloading, setReloading] = useState(false);
  const start: LimitValues = opened.effective;
  const [warning, setWarning] = useState(start.warning === null ? "" : String(start.warning));
  const [critical, setCritical] = useState(start.critical === null ? "" : String(start.critical));
  const [sustained, setSustained] = useState(String(start.sustained));
  const [error, setError] = useState<unknown>(null);
  const [setServer, savingServer] = useSetServerLimitMutation();
  const [setFleet, savingFleet] = useSetFleetLimitMutation();
  const [clear, clearing] = useClearServerLimitMutation();
  const busy = savingServer.isLoading || savingFleet.isLoading || clearing.isLoading || reloading;
  const values = { warning: toNumber(warning), critical: toNumber(critical), sustained: Number(sustained) };

  async function refused(problem: { code?: string }) {
    setError(problem);
    if (problem.code !== "stale_version") return;
    setReloading(true);
    const fresh = await reload();
    if (fresh) setRule(fresh);
    setReloading(false);
  }

  async function save(event: FormEvent, scope: "server" | "fleet") {
    event.preventDefault();
    setError(null);
    const result = scope === "server"
      ? await setServer({ serverId, key: rule.key, ...values, version: rule.override_version ?? 0 })
      : await setFleet({ key: rule.key, ...values, version: rule.fleet?.version ?? 0 });
    if (result.error) {
      await refused(result.error);
      return;
    }
    toast.success(tx(scope === "server" ? "Limit saved for this server." : "Limit saved for every server without its own."));
    onClose();
  }

  async function removeOverride() {
    if (!rule.override) return;
    setError(null);
    const result = await clear({ serverId, key: rule.key, version: rule.override.version });
    if (result.error) {
      await refused(result.error);
      return;
    }
    toast.success(tx("This server uses the fleet value again."));
    onClose();
  }

  const field = (label: string, bounds: [number, number] | null, value: string, change: (value: string) => void, mode: "decimal" | "numeric") => (
    <Field label={label} hint={bounds ? fill("Allowed: {from} to {to}", { from: bounds[0], to: bounds[1] }) : tx("Allowed: fixed")}>
      <Input inputMode={mode} disabled={!bounds} value={value} onChange={(event) => change(latinNumber(event.target.value))} />
    </Field>
  );
  const unit = statusUnit(rule.unit, language);

  return (
    <SheetFrame title={fill("{rule} limits", { rule: statusName(rule.label, language) })} description={tx("Change when this value warns and when it is critical.")}>
      <form noValidate onSubmit={(event) => save(event, "server")} className="flex min-h-0 flex-1 flex-col">
        <SheetBody>
          <p className="m-0 text-[13px] leading-[1.6] text-t2">
            {rule.lower_is_worse ? `${tx("Lower is worse.")} ` : ""}{tx("Each value moves only inside its bounds; a limit can be changed, never removed. Changes are recorded in the audit log.")}
          </p>
          <FieldPair>
            {field(fill("Warning ({unit})", { unit }), rule.bounds.warning, warning, setWarning, "decimal")}
            {field(fill("Critical ({unit})", { unit }), rule.bounds.critical, critical, setCritical, "decimal")}
          </FieldPair>
          {rule !== opened && (
            <p role="status" className="m-0 rounded-lg bg-warn-tint px-3.5 py-3 text-[13px] leading-[1.6] text-warn-text">
              {fill("Saved now: warning {warning}, critical {critical}, for {sustained}.", {
                warning: statusText(limitText(rule.effective.warning, rule.unit), language), critical: statusText(limitText(rule.effective.critical, rule.unit), language),
                sustained: statusText(limitText(rule.effective.sustained, "s"), language),
              })}
            </p>
          )}
          {field(tx("Sustained for (seconds)"), rule.bounds.sustained, sustained, setSustained, "numeric")}
        </SheetBody>
        <SheetFooter>
          <FormError message={error ? tx(describeApiError(error)) : null} />
          <div className="flex flex-wrap justify-end gap-2">
            {rule.override && <Button type="button" variant="ghost" size="large" className="me-auto" disabled={busy} onClick={removeOverride}>{tx("Use the fleet value")}</Button>}
            <Button type="button" variant="secondary" size="large" disabled={busy} onClick={(event) => save(event, "fleet")}>{tx("Save for every server")}</Button>
            <Button type="submit" size="large" disabled={busy}>{tx("Save for this server")}</Button>
          </div>
        </SheetFooter>
      </form>
    </SheetFrame>
  );
}

/**
 * The alert limits of a server's rules on report data (observability O3), on the status page's "Alert limits" tab
 * (O4): the values in force, where they come from, the last level each rule saw (muted in maintenance), and the drift
 * between the entered and reported inventory. Read with a server reader's permission; holders of monitoring.limits
 * change a rule for this server or for the fleet.
 */
export function AlertLimits({ serverId, canEdit }: { serverId: string; canEdit: boolean }) {
  const { language } = useT();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { data, isLoading, isError, error, refetch } = useGetServerLimitsQuery(serverId);
  const [editing, setEditing] = useState<LimitRule | null>(null);
  const drift = Object.entries(data?.drift ?? {});
  const show = (value: number | null, unit: string) => <span className="whitespace-nowrap tabular-nums">{statusText(limitText(value, unit), language)}</span>;

  return (
    <Section id="limits-heading" title={tx("Alert limits · section")}
      subtitle={tx(canEdit ? "Each limit moves only inside its hard bounds; every change is recorded." : "Read only: your role cannot change a limit.")}>
      {isLoading && <Nothing>{tx("Loading…")}</Nothing>}
      {isError && <div className="p-4"><QueryError title={tx("The alert limits could not be loaded.")} error={error} retry={refetch} /></div>}
      {drift.length > 0 && (
        <p className="mx-5 my-4 rounded-lg bg-warn-tint px-3.5 py-3 text-[13px] leading-[1.6] text-warn-text" aria-label={tx("Inventory drift")}>
          {tx("Reported inventory differs from the record:")}{" "}
          {drift.map(([name, mark]) => fill("{name} {entered} recorded, {reported} reported", { name: tx(DRIFT_LABELS[name] ?? name), entered: mark.entered, reported: mark.reported })).join(language === "ar" ? "؛ " : "; ")}.
        </p>
      )}
      {data && (
        <div className={drift.length > 0 ? "border-t border-line" : undefined}>
          <StatusTable label={tx("Alert limits · section")} head={
            <>
              {["Rule", "Warning", "Critical", "Sustained", "Now · state"].map((heading) => <th key={heading} role="columnheader" scope="col" className={HEAD}>{tx(heading)}</th>)}
              {canEdit && <th role="columnheader" scope="col" className={HEAD}><span className="sr-only">{tx("Actions")}</span></th>}
            </>
          }>
            {data.results.map((rule) => {
              const state = data.states[rule.key];
              const source = rule.override ? "this server" : rule.fleet ? "every server" : "default";
              const badge = !state?.level ? null : state.muted ? "muted" : state.level === "ok" ? "healthy" : state.level;
              const name = statusName(rule.label, language);
              return (
                <tr role="row" key={rule.key}>
                  <td role="cell" data-label={tx("Rule")} className={CELL}>
                    <span className="font-medium">{name}</span>{" "}
                    <span className="text-[12px] text-t3">({tx(`${source} · rule`)}{rule.editable ? "" : `${language === "ar" ? "،" : ","} ${tx("fixed · rule")}`})</span>
                  </td>
                  <td role="cell" data-label={tx("Warning")} className={CELL}>{show(rule.effective.warning, rule.unit)}</td>
                  <td role="cell" data-label={tx("Critical")} className={CELL}>{show(rule.effective.critical, rule.unit)}</td>
                  <td role="cell" data-label={tx("Sustained")} className={CELL}>{show(rule.effective.sustained || null, "s")}</td>
                  <td role="cell" data-label={tx("Now · state")} className={CELL}>
                    {badge ? <ValueBadge badge={badge} /> : "—"}
                    <span className="sr-only">{tx(`${state?.level ?? "no value"} · state`)}{state?.muted ? ` (${tx("muted · state")})` : ""}</span>
                  </td>
                  {canEdit && (
                    <td role="cell" data-label={tx("Actions")} className={CELL}>
                      {rule.editable && <Button type="button" variant="secondary" size="compact" onClick={() => setEditing(rule)} aria-label={fill("Change {rule}", { rule: name })}>{tx("Change")}</Button>}
                    </td>
                  )}
                </tr>
              );
            })}
          </StatusTable>
        </div>
      )}
      <Dialog open={editing !== null} onOpenChange={(open) => { if (!open) setEditing(null); }}>
        {editing && <LimitDialog serverId={serverId} rule={editing} reload={async () => (await refetch()).data?.results.find((one) => one.key === editing.key)} onClose={() => setEditing(null)} />}
      </Dialog>
    </Section>
  );
}
