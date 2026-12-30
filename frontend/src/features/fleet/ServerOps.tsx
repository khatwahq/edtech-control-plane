import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { FieldPair, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { LabeledSelect } from "@/components/ui/select-field";
import { CurrencyField } from "@/features/finance/CurrencyField";
import { staleCurrent } from "@/features/rbac/rbacApi";
import { useT } from "@/i18n";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { formatExactIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type CostPeriod, type Server, useEndMaintenanceMutation, useSetCostMutation, useStartMaintenanceMutation } from "./fleetApi";

/** A local `datetime-local` value `hours` from now (minutes precision), the default end of a window. */
function localIn(hours: number): string {
  const at = new Date(Date.now() + hours * 3_600_000);
  at.setSeconds(0, 0);
  return new Date(at.getTime() - at.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

/**
 * Puts a ready server into maintenance (servers.manage): a reason and an end, 5 minutes to 24 hours away. While it
 * lasts, the down, certificate and renewal alerts of this server are muted; anything else still alerts. The server
 * ends it by itself at the planned end. Starting again within an hour of the end needs an Owner.
 */
export function StartMaintenance({ server }: { server: Server }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [until, setUntil] = useState(() => localIn(2));
  const [version, setVersion] = useState(server.version);
  const [start, state] = useStartMaintenanceMutation();
  const [error, setError] = useState<unknown>(null);
  const fields = fieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (state.isLoading) return;
    setError(null);
    const result = await start({ id: server.id, version, reason, until: new Date(until).toISOString() });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<Server>(result.error);
      if (current) setVersion(current.version);
      return;
    }
    toast.success(fill("Maintenance started."));
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setOpen(next); if (next) { setVersion(server.version); setError(null); } }}>
      <DialogTrigger asChild>
        <Button type="button" variant="secondary" size="sm">{fill("Start maintenance")}</Button>
      </DialogTrigger>
      {open && (
        <SheetFrame title={fill("Start maintenance on {name}", { name: server.label })} description={fill("Until it ends, this server's down, certificate and renewal alerts are muted.")}>
          <SheetForm onSubmit={submit} busy={state.isLoading} disabled={!reason.trim() || !until} submit={fill("Start maintenance")}
            error={error && !Object.keys(fields).length ? fill(describeApiError(error)) : null}>
            <p className="m-0 text-[13px] leading-[1.65] text-t2">
              {fill("Until it ends, this server's down, certificate and renewal alerts are muted.")} {fill("It ends by itself at the time below (24 hours at most), or earlier with End maintenance.")}
            </p>
            <Field required label={fill("Reason")} hint={fill("Kept with the window. No passwords, keys or other secrets.")} error={fields.reason?.map((message) => fill(message)).join(" ")}>
              <Input required maxLength={200} dir="auto" value={reason} onChange={(event) => setReason(event.target.value)} />
            </Field>
            <Field required label={fill("Ends at (your time)")} hint={until ? fill("{time} in Cairo", { time: formatExactIn(new Date(until).toISOString(), language) }) : undefined} error={fields.until?.map((message) => fill(message)).join(" ")}>
              <Input type="datetime-local" required value={until} onChange={(event) => setUntil(event.target.value)} />
            </Field>
          </SheetForm>
        </SheetFrame>
      )}
    </Dialog>
  );
}

export function EndMaintenance({ server }: { server: Server }) {
  const fill = useFilledBoardText();
  const [end] = useEndMaintenanceMutation();
  return (
    <ConfirmAction
      trigger="End maintenance"
      title={fill("End maintenance on {name}?", { name: server.label })}
      confirmLabel="End maintenance"
      success="Maintenance ended."
      description={<p>{fill("The server is ready again, and every alert it raises is sent from the next check (within a minute).")}</p>}
      version={server.version}
      run={(version) => end({ id: server.id, version })}
    />
  );
}

/** Arabic digits and the Arabic decimal mark (٢٤٫٥) are kept as 24.5, the only form the server takes. */
const latinAmount = (typed: string) => typed.replace(/[٠-٩۰-۹]/g, (digit) => String(digit.charCodeAt(0) & 0xf)).replace("٫", ".");

const PERIODS: { value: CostPeriod; label: string }[] = [{ value: "month", label: "Per month" }, { value: "year", label: "Per year" }];

/** What the server costs (servers.costs only): amount, currency and period together, or all cleared. */
export function CostEditor({ server }: { server: Server }) {
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState(server.cost_amount ?? "");
  const [currency, setCurrency] = useState(server.cost_currency ?? "");
  const [recorded, setRecorded] = useState(currency); // stays offered, hidden or not, also after another one is picked
  const [period, setPeriod] = useState<CostPeriod | "">(server.cost_period ?? "");
  const [version, setVersion] = useState(server.version);
  const [save, state] = useSetCostMutation();
  const [error, setError] = useState<unknown>(null);
  const [shown, setShown] = useState<Record<string, string>>({});
  const fields = fieldErrors(error);

  /** What the server would refuse, said under its field before anything is sent. */
  function problems(): Record<string, string> {
    const found: Record<string, string> = {};
    if (!/^\d{1,8}(\.\d{1,2})?$/.test(amount.trim())) found.cost_amount = "Write an amount, with two decimals at most.";
    if (!/^[A-Za-z]{3}$/.test(currency.trim())) found.cost_currency = "Choose a currency.";
    return found;
  }
  const wrong = (name: string) => (shown[name] ? fill(shown[name]) : fields[name]?.map((message) => fill(message)).join(" "));

  function reset(from: Server) {
    setAmount(from.cost_amount ?? "");
    setCurrency(from.cost_currency ?? "");
    setPeriod(from.cost_period ?? "");
    setVersion(from.version);
  }

  async function submit(event: FormEvent, clear = false) {
    event.preventDefault();
    if (state.isLoading) return;
    setError(null);
    const found = clear ? {} : problems();
    setShown(found);
    if (Object.keys(found).length) return;
    const body = clear
      ? { cost_amount: null, cost_currency: "", cost_period: "" as const }
      : { cost_amount: amount.trim(), cost_currency: currency.trim().toUpperCase(), cost_period: period };
    const result = await save({ id: server.id, version, ...body });
    if (result.error) {
      setError(result.error);
      const current = staleCurrent<Server>(result.error);
      if (current) setVersion(current.version);
      return;
    }
    toast.success(fill(clear ? "Cost cleared." : "Cost saved."));
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setOpen(next); if (next) { reset(server); setRecorded(server.cost_currency ?? ""); setError(null); setShown({}); } }}>
      <DialogTrigger asChild>
        <Button type="button" variant="secondary" size="sm">{fill("Edit cost")}</Button>
      </DialogTrigger>
      {open && (
        <SheetFrame title={fill("Cost of {name}", { name: server.label })} description={fill("Only people who may see server costs see and change this.")}>
          <SheetForm onSubmit={(event) => submit(event)} busy={state.isLoading} disabled={!amount.trim() || !currency.trim() || !period} submit={fill("Save cost")}
            note={fill("Only people who may see server costs see and change this.")} error={error && !Object.keys(fields).length ? fill(describeApiError(error)) : null}>
            <FieldPair>
              <Field required label={fill("Amount")} error={wrong("cost_amount")}>
                <Input required inputMode="decimal" maxLength={11} dir="ltr" className="font-mono tabular-nums" value={amount} onChange={(event) => setAmount(latinAmount(event.target.value))} />
              </Field>
              <CurrencyField error={wrong("cost_currency")} value={currency} own={[recorded, server.cost_currency ?? "", ...(server.cost_currencies ?? [])]} onChange={setCurrency} />
            </FieldPair>
            <LabeledSelect label={fill("Period")} value={period} error={wrong("cost_period")} onValueChange={(value) => setPeriod(value as CostPeriod)} options={PERIODS.map(({ value, label }) => ({ value, label: fill(label) }))} />
            {server.cost_amount != null && (
              <Button type="button" variant="secondary" className="self-start" disabled={state.isLoading} onClick={(event) => submit(event, true)}>{fill("Clear cost")}</Button>
            )}
          </SheetForm>
        </SheetFrame>
      )}
    </Dialog>
  );
}
