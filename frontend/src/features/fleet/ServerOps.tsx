import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { LabeledSelect } from "@/components/ui/select-field";
import { describeApiError, fieldErrors } from "@/lib/api/errorMessages";
import { staleCurrent } from "@/features/rbac/rbacApi";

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
    toast.success("Maintenance started.");
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setOpen(next); if (next) { setVersion(server.version); setError(null); } }}>
      <DialogTrigger asChild>
        <Button type="button" variant="outline" size="sm">Start maintenance</Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[525px]">
          <DialogHeader>
            <DialogTitle>Start maintenance on {server.label}</DialogTitle>
          </DialogHeader>
          <DialogDescription>
            Until it ends, this server's down, certificate and renewal alerts are muted. It ends by itself at the time
            below (24 hours at most), or earlier with End maintenance.
          </DialogDescription>
          <form onSubmit={submit} className="grid gap-4">
            <Field label="Reason" hint="Kept with the window. No passwords, keys or other secrets.">
              <Input required maxLength={200} value={reason} onChange={(event) => setReason(event.target.value)} />
            </Field>
            <FormError message={fields.reason?.join(" ")} />
            <Field label="Ends at (your time)">
              <Input type="datetime-local" required value={until} onChange={(event) => setUntil(event.target.value)} />
            </Field>
            <FormError message={fields.until?.join(" ")} />
            <FormError message={error && !Object.keys(fields).length ? describeApiError(error) : null} />
            <DialogFooter>
              <Button type="submit" disabled={state.isLoading || !reason.trim() || !until}>Start maintenance</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}

export function EndMaintenance({ server }: { server: Server }) {
  const [end] = useEndMaintenanceMutation();
  return (
    <ConfirmAction
      trigger="End maintenance"
      title={`End maintenance on ${server.label}?`}
      confirmLabel="End maintenance"
      success="Maintenance ended."
      description={<p>The server is ready again, and every alert it raises is sent from the next check (within a minute).</p>}
      version={server.version}
      run={(version) => end({ id: server.id, version })}
    />
  );
}

const PERIODS: { value: CostPeriod; label: string }[] = [{ value: "month", label: "Per month" }, { value: "year", label: "Per year" }];

/** What the server costs (servers.costs only): amount, currency and period together, or all cleared. */
export function CostEditor({ server }: { server: Server }) {
  const [open, setOpen] = useState(false);
  const [amount, setAmount] = useState(server.cost_amount ?? "");
  const [currency, setCurrency] = useState(server.cost_currency ?? "");
  const [period, setPeriod] = useState<CostPeriod | "">(server.cost_period ?? "");
  const [version, setVersion] = useState(server.version);
  const [save, state] = useSetCostMutation();
  const [error, setError] = useState<unknown>(null);
  const fields = fieldErrors(error);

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
    toast.success(clear ? "Cost cleared." : "Cost saved.");
    setOpen(false);
  }

  return (
    <Dialog open={open} onOpenChange={(next) => { setOpen(next); if (next) { reset(server); setError(null); } }}>
      <DialogTrigger asChild>
        <Button type="button" variant="outline" size="sm">Edit cost</Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[525px]">
          <DialogHeader>
            <DialogTitle>Cost of {server.label}</DialogTitle>
          </DialogHeader>
          <DialogDescription>Only people with servers.costs see and change this.</DialogDescription>
          <form onSubmit={(event) => submit(event)} className="grid gap-4">
            <Field label="Amount">
              <Input required inputMode="decimal" pattern="[0-9]+(\.[0-9]{1,2})?" maxLength={12} dir="ltr" value={amount}
                onChange={(event) => setAmount(event.target.value)} />
            </Field>
            <FormError message={fields.cost_amount?.join(" ")} />
            <Field label="Currency" hint="Three letters, for example EUR or USD.">
              <Input required maxLength={3} pattern="[A-Za-z]{3}" dir="ltr" value={currency} onChange={(event) => setCurrency(event.target.value)} />
            </Field>
            <FormError message={fields.cost_currency?.join(" ")} />
            <LabeledSelect label="Period" value={period} onValueChange={(value) => setPeriod(value as CostPeriod)} options={PERIODS} />
            <FormError message={fields.cost_period?.join(" ")} />
            <FormError message={error && !Object.keys(fields).length ? describeApiError(error) : null} />
            <DialogFooter>
              {server.cost_amount != null && (
                <Button type="button" variant="outline" disabled={state.isLoading} onClick={(event) => submit(event, true)}>
                  Clear cost
                </Button>
              )}
              <Button type="submit" disabled={state.isLoading || !amount.trim() || !currency.trim() || !period}>Save cost</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
