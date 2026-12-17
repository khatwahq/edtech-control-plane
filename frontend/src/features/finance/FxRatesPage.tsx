import { Plus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { fieldErrors } from "@/lib/api/errorMessages";
import { formatExact, formatMonth } from "@/lib/datetime";

import { fxErrorText, isStale } from "./codes";
import { type FxRate, useCreateFxRateMutation, useGetFxRatesQuery } from "./financeApi";
import { CURRENCY_RE } from "./format";

const MONTH_RE = /^\d{4}-(0[1-9]|1[0-2])$/;
const RATE_RE = /^\d+(\.\d+)?$/; // digits and one dot: sent as typed, a string, never turned into a number
const NOTE_MAX = 100;

interface Draft {
  month: string;
  from: string;
  to: string;
  value: string;
  note: string;
}

function readDraft(draft: Draft): Record<string, string> {
  const errors: Record<string, string> = {};
  if (!MONTH_RE.test(draft.month.trim())) errors.month = "Give the month as YYYY-MM.";
  if (!CURRENCY_RE.test(draft.from.trim())) errors.from = "Give a currency as its three-letter ISO code, in capitals.";
  if (!CURRENCY_RE.test(draft.to.trim())) errors.to = "Give a currency as its three-letter ISO code, in capitals.";
  if (!errors.from && !errors.to && draft.from.trim() === draft.to.trim()) errors.to = "A rate converts between two different currencies.";
  if (!RATE_RE.test(draft.value.trim())) errors.value = "Write the rate in digits, with at most one dot.";
  if (draft.note.trim().length > NOTE_MAX) errors.note = `The source note is at most ${NOTE_MAX} characters.`;
  return errors;
}

/**
 * Enter a month's rate (finance.manage, step-up finance.fx). It names the rate it replaces (the current one of the
 * month and pair in the list, or none), so a rate someone entered meanwhile is never replaced unseen: the API answers
 * 409 stale_version, and the list is reloaded.
 */
function RateForm({ rates, onDone }: { rates: FxRate[]; onDone: () => void }) {
  const [draft, setDraft] = useState<Draft>({ month: "", from: "", to: "", value: "", note: "" });
  const [shown, setShown] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [create, creating] = useCreateFxRateMutation();
  const fields = fieldErrors(error);
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (creating.isLoading) return;
    setError(null);
    const errors = readDraft(draft);
    setShown(errors);
    if (Object.keys(errors).length) return;
    const [month, from, to] = [draft.month.trim(), draft.from.trim(), draft.to.trim()];
    const current = rates.find((one) => one.current && one.month === month && one.from_currency === from && one.to_currency === to);
    const result = await create({
      month, from_currency: from, to_currency: to, rate: draft.value.trim(), source_note: draft.note.trim(), replaces: current?.id ?? null,
    });
    if (result.error) {
      setError(result.error);
      return;
    }
    toast.success("Exchange rate saved.");
    onDone();
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <Field label="Month" hint="YYYY-MM: this month or an earlier one.">
        <Input inputMode="numeric" placeholder="YYYY-MM" value={draft.month} onChange={(event) => set({ month: event.target.value })} />
      </Field>
      <FormError message={shown.month ?? fields.month?.join(" ")} />
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="grid gap-2">
          <Field label="From currency" hint="The currency converted, e.g. the servers' cost.">
            <Input value={draft.from} maxLength={3} onChange={(event) => set({ from: event.target.value.toUpperCase() })} />
          </Field>
          <FormError message={shown.from ?? fields.from_currency?.join(" ")} />
        </div>
        <div className="grid gap-2">
          <Field label="To currency" hint="The currency of the margin: the client's invoices.">
            <Input value={draft.to} maxLength={3} onChange={(event) => set({ to: event.target.value.toUpperCase() })} />
          </Field>
          <FormError message={shown.to ?? fields.to_currency?.join(" ")} />
        </div>
      </div>
      <Field label="Rate" hint="How many of the second currency one of the first buys in that month.">
        <Input inputMode="decimal" value={draft.value} onChange={(event) => set({ value: event.target.value })} />
      </Field>
      <FormError message={shown.value ?? fields.rate?.join(" ")} />
      <Field label="Source note" hint="Where the rate comes from (optional, 100 characters at most).">
        <Input value={draft.note} onChange={(event) => set({ note: event.target.value })} />
      </Field>
      <FormError message={shown.note ?? fields.source_note?.join(" ")} />
      <FormError message={error && !Object.keys(fields).length ? fxErrorText(error) : null} />
      {isStale(error) && <p className="text-sm text-ui-ink-muted">The list below the dialog shows the rate entered meanwhile.</p>}
      <DialogFooter>
        <Button type="submit" disabled={creating.isLoading}>Save rate</Button>
      </DialogFooter>
    </form>
  );
}

function EnterRate({ rates }: { rates: FxRate[] }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button type="button" className="gap-2"><Plus className="h-4 w-4" aria-hidden="true" />Enter a rate</Button>
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[625px] max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Enter an exchange rate</DialogTitle>
          </DialogHeader>
          <DialogDescription>
            Saving asks for a code from your authenticator. A rate is never changed: a new one for the same month and
            currencies replaces it, and the old one stays in the list.
          </DialogDescription>
          <RateForm rates={rates} onDone={() => setOpen(false)} />
        </DialogContent>
      )}
    </Dialog>
  );
}

/**
 * The monthly exchange rates (design/finance.md §1.7, §6.3), in the Settings area as the finance Settings are: entered
 * by hand (the panel calls no rate API), used by the revenue dashboard to convert a server cost into the currency of
 * a client's invoices for that month, in that direction only. Read with finance.view or finance.manage; entered with
 * finance.manage only. Every rate stays: the newest of a month and pair is the one in use.
 */
export function FxRatesPage() {
  const me = useMe();
  const canManage = hasPermission(me, "finance.manage");
  const { currentData, error, refetch } = useGetFxRatesQuery();
  const rates = currentData?.results;
  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="font-ui-display text-2xl font-semibold text-ui-ink">Exchange rates</h1>
        {canManage && rates && <EnterRate rates={rates} />}
      </div>
      <p className="text-sm text-ui-ink-muted">
        A month's rate converts a server cost into the currency of a client's invoices on the revenue dashboard. A month
        without a rate for that pair shows "No rate" instead of a margin. A rate is only used in the direction it was
        entered.
      </p>
      {error ? (
        <QueryError title="Could not load the exchange rates" error={error} retry={refetch} />
      ) : !rates ? (
        <Spinner />
      ) : !rates.length ? (
        <p className="text-sm text-ui-ink-muted">No rate entered yet: every margin in another currency shows "No rate".</p>
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-ui-line bg-ui-card">
          <Table aria-label="Exchange rates">
            <TableHeader>
              <TableRow>
                <TableHead>Month</TableHead>
                <TableHead>Currencies</TableHead>
                <TableHead>Rate</TableHead>
                <TableHead>Source</TableHead>
                <TableHead>Entered</TableHead>
                <TableHead>State</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rates.map((one) => (
                <TableRow key={one.id}>
                  <TableCell className="whitespace-nowrap">{formatMonth(one.month)}</TableCell>
                  <TableCell className="whitespace-nowrap">{`${one.from_currency} to ${one.to_currency}`}</TableCell>
                  <TableCell className="whitespace-nowrap font-medium">{one.rate}</TableCell>
                  <TableCell>{one.source_note || <span className="text-ui-ink-muted">—</span>}</TableCell>
                  <TableCell className="whitespace-nowrap">{`${one.entered_by.name || "—"}, ${formatExact(one.entered_at)}`}</TableCell>
                  <TableCell>{one.current ? <Badge>In use</Badge> : <Badge variant="outline">Replaced</Badge>}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {!canManage && <p className="text-xs text-ui-ink-muted">Only someone with finance.manage can enter a rate.</p>}
    </section>
  );
}
