import * as DialogPrimitive from "@radix-ui/react-dialog";
import { TriangleAlert } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useParams } from "react-router";
import { toast } from "sonner";

import { DetailHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { initialsOf } from "@/features/fleet/hub/hubData";
import { useT } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";
import { formatExactIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { conflictErrorText, labelOf, METHOD_TEXT } from "./codes";
import { formatMinorUnits, short } from "./format";
import { type Conflict, type ConflictSide, KEPT, type ReportTotal, useGetConflictQuery, useResolveConflictMutation } from "./financeApi";
import { type FinanceText, useFinanceText } from "./text";

/** A side of the comparison: the kept report, or candidate N. */
interface Column {
  choice: string;
  title: string;
  side: ConflictSide;
  kept: boolean;
}

const STATE: Record<string, [string, BadgeTone]> = {
  accepted: ["Counts now", "ok"],
  chosen: ["Counts now", "ok"],
  superseded: ["Superseded by a newer version", "neutral"],
  rejected: ["Not used", "neutral"],
  open: ["Waiting for a decision", "warn"],
};

function columnsOf(conflict: Conflict, tx: FinanceText["tx"]): Column[] {
  return [
    { choice: KEPT, title: tx("Kept report"), side: conflict.kept, kept: true },
    ...conflict.candidates.map((side, index) => ({ choice: side.id, title: tx("Candidate {n}", { n: index + 1 }), side, kept: false })),
  ];
}

interface Row {
  key: string;
  label: string;
  values: string[];
  mono?: boolean;
}

const totalKey = (total: ReportTotal) => `${total.currency} ${total.method}`;

/** The compared fields, one row each; a total row per (method, currency) any side carries. */
function rowsOf(columns: Column[], totalsVisible: boolean, language: "en" | "ar", { tx, unit }: FinanceText): Row[] {
  const rows: Row[] = [
    { key: "received", label: tx("Received (Cairo)"), values: columns.map((c) => formatExactIn(c.side.received_at, language)) },
    { key: "signer", label: tx("Signed by key"), mono: true, values: columns.map((c) => short(c.side.signed_by)) },
    { key: "sha", label: tx("Content fingerprint"), mono: true, values: columns.map((c) => short(c.side.payload_sha256)) },
  ];
  if (!totalsVisible) return rows;
  const totals = new Map(columns.flatMap((c) => (c.side.totals ?? []).map((total) => [totalKey(total), total] as const)));
  for (const [key, { currency, method }] of [...totals].sort(([a], [b]) => a.localeCompare(b))) {
    const values = columns.map((c) => {
      const total = c.side.totals?.find((one) => totalKey(one) === key);
      return total ? tx("{amount} ({n} paid)", { amount: formatMinorUnits(total.paid_minor, total.exponent), n: total.paid_count }) : "—";
    });
    const known = labelOf(METHOD_TEXT, method.toLowerCase());
    rows.push({ key: `total:${key}`, label: `${known === method.toLowerCase() ? method : tx(known)} · ${unit(currency)}`, values });
  }
  return rows;
}

const differs = (row: Row) => new Set(row.values).size > 1;

function Warn({ role, children }: { role?: "status" | "alert"; children: ReactNode }) {
  return (
    <div role={role} className="flex items-start gap-2.5 rounded-lg bg-warn-tint px-3.5 py-3 text-[13px] leading-[1.6] text-t1">
      <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-4 flex-none text-warn-text" /><span className="min-w-0">{children}</span>
    </div>
  );
}

/**
 * The confirm step: the version picked, what changes, and the action. The server then asks for the step-up (the panel's
 * StepUpDialog) and answers; a refusal is said here in words, each 409 in its own.
 */
function UseVersion({ conflict, column, close }: { conflict: Conflict; column: Column; close: () => void }) {
  const { tx, month } = useFinanceText();
  const [resolve, state] = useResolveConflictMutation();
  const [error, setError] = useState<unknown>(null);
  const othersLeft = conflict.candidates.some((side) => side.id !== column.choice && side.state === "open");

  async function confirm(event: FormEvent) {
    event.preventDefault();
    if (state.isLoading || error) return;
    const result = await resolve({ id: conflict.id, choice: column.choice, version: conflict.version });
    if (result.error) { setError(result.error); return; }
    toast.success(tx(column.kept && conflict.newer_version !== null ? "Conflict resolved." : column.kept ? "Conflict resolved: the kept report still counts." : "Conflict resolved: the chosen report now counts."));
    close();
  }

  return (
    <DialogPrimitive.Root open onOpenChange={(open) => { if (!open) close(); }}>
      <SheetFrame title={tx("Use this version?")} description={tx("What choosing this report changes")}>
        <SheetForm onSubmit={(event) => void confirm(event)} busy={state.isLoading || Boolean(error)} error={error ? tx(conflictErrorText(error)) : null}
          submit={tx(state.isLoading ? "Resolving…" : "Use this version")} note={tx("You will be asked for your authenticator code to confirm.")}>
          <div className="flex flex-col gap-1">
            <span className="text-[14.5px] font-semibold text-t1">{column.title}</span>
            <span className="text-[13px] text-t3">{tx("{client} · {month} · version {n}", { client: conflict.client.name, month: month(conflict.period), n: conflict.report_version })}</span>
          </div>
          <section aria-labelledby="what-happens" className="flex flex-col gap-2.5 rounded-xl bg-soft p-4">
            <h3 id="what-happens" className="m-0 text-[13.5px] font-semibold text-t1">{tx("What happens · section")}</h3>
            <ul className="m-0 flex list-disc flex-col gap-1.5 ps-5 text-[13px] leading-[1.6] text-t2">
              <li>{column.kept && conflict.newer_version !== null ? tx("The conflict is closed. Version {n} still counts for this month.", { n: conflict.newer_version })
                : column.kept ? tx("The kept report stays the one that counts for this month.")
                : tx("This report ({sha}) becomes the one that counts for this version. The kept report is marked as not used and stays stored.", { sha: short(column.side.payload_sha256) })}</li>
              {othersLeft && <li>{tx("The other reports are marked as not used and stay stored.")}</li>}
              <li>{tx("Every alert of this conflict is closed. Your choice is recorded in the audit log.")}</li>
            </ul>
          </section>
          {conflict.invoiced && <Warn>{tx("This month is already invoiced. The invoice is not changed: decide on a credit note or an adjustment separately.")}</Warn>}
        </SheetForm>
      </SheetFrame>
    </DialogPrimitive.Root>
  );
}

/** The reports side by side: one column each with its state and its action, one row per field, the differing ones marked. */
function Comparison({ conflict, columns, rows, onPick }: { conflict: Conflict; columns: Column[]; rows: Row[]; onPick?: (column: Column) => void }) {
  const { tx } = useFinanceText();
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <p className="m-0 text-[12.5px] text-t3 min-[700px]:hidden">{tx("Scroll sideways to see every report and its button.")}</p>
      <div className="overflow-x-auto">
        <table aria-label={tx("Reports side by side")} className="border-collapse text-[13px]" style={{ width: "100%", minWidth: 170 + columns.length * 210 }}>
          <thead>
            <tr className="border-b border-line align-top">
              <th scope="col" className="w-[24%] pb-3.5 pe-4 text-start text-[12.5px] font-medium text-t3">{tx("Field · section")}</th>
              {columns.map((column) => {
                const [words, tone] = STATE[column.side.state] ?? [column.side.state, "neutral" as const];
                return (
                  <th key={column.choice} scope="col" className="pb-3.5 pe-4 text-start font-normal">
                    <div className="flex flex-col items-start gap-2">
                      <h3 className="m-0 text-[14px] font-semibold text-t1">{column.title}</h3>
                      <StatusBadge dot tone={tone}>{tx(words)}</StatusBadge>
                      {onPick && (column.kept || column.side.state === "open") && (
                        <Button type="button" variant="secondary" size="compact" onClick={() => onPick(column)} disabled={conflict.newer_version !== null && !column.kept}
                          aria-label={`${tx("Use this version")}: ${column.title}`}>{tx("Use this version")}</Button>
                      )}
                    </div>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key} data-differs={differs(row) || undefined} className="border-b border-line last:border-b-0">
                <th scope="row" className="py-3 pe-4 text-start align-top font-medium text-t2">
                  <span className="flex flex-wrap items-center gap-2">{row.label}{differs(row) && <StatusBadge tone="warn">{tx("Differs")}</StatusBadge>}</span>
                </th>
                {row.values.map((value, index) => (
                  <td key={columns[index]!.choice} className={cn("py-3 pe-4 text-start align-top [overflow-wrap:anywhere]", differs(row) ? "font-medium text-t1" : "text-t2")}>
                    <span dir="auto" className={cn(row.mono && "font-mono text-[12.5px]")}>{value}</span>
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/**
 * "Resolve conflict" (`/finance/conflicts/<kept report id>`; FQ12, decision 44): two or more reports of one month and
 * version side by side, their differences marked, and "Use this version" on each for a finance.manage holder while the
 * conflict is open. Reached from the conflict alert's link; no export, no copy, no print (decision 22).
 */
export function ConflictPage() {
  const { id = "" } = useParams();
  const me = useMe();
  const { language } = useT();
  const text = useFinanceText();
  const { tx, month } = text;
  const canResolve = hasPermission(me, "finance.view") && hasPermission(me, "finance.manage");
  const conflict = useGetConflictQuery(id);
  const [picked, setPicked] = useState<Column | null>(null);
  const data = conflict.currentData;

  if (conflict.isError) {
    const missing = (conflict.error as Partial<ApiError>).status === 404;
    return (
      <section className="container">
        <QueryError title={tx(missing ? "This conflict does not exist" : "Could not load this conflict")} error={conflict.error} retry={conflict.refetch} />
      </section>
    );
  }
  if (!data) {
    return (
      <section className="container flex flex-col gap-6" role="status" aria-label={tx("Loading the conflict…")}>
        <Skeleton aria-hidden className="h-16 w-72" /><Skeleton aria-hidden className="h-[360px] w-full rounded-xl" />
      </section>
    );
  }

  const open = data.state === "open";
  const columns = columnsOf(data, tx);
  const rows = rowsOf(columns, data.totals_visible, language, text);
  const differing = rows.filter(differs).length;

  return (
    <section className="container flex min-w-0 flex-col gap-6">
      <DetailHeader
        crumbs={[{ label: tx("Alerts"), to: "/alerts" }, { label: tx("Resolve conflict") }]}
        avatar={initialsOf(data.client.name)}
        title={tx("Resolve conflict")}
        meta={<>
          <StatusBadge dot tone={open ? "warn" : "ok"}>{tx(open ? "Needs a decision" : "Resolved")}</StatusBadge>
          <span className="text-[13px] text-t3">{tx("{client} · {month} · version {n}", { client: data.client.name, month: month(data.period), n: data.report_version })}</span>
        </>}
      />

      <div className="flex flex-col gap-3">
        <p className="m-0 max-w-[820px] text-[13.5px] leading-[1.65] text-t2">
          {columns.length === 2 ? tx("Two different reports claim this version: a broken agent or a forged report.") : tx("{n} different reports claim this version: a broken agent or a forged report.", { n: columns.length })}{" "}
          {tx(!open ? "A finance manager has chosen the report that counts." : data.newer_version !== null ? "Nothing closes this conflict by itself: a finance manager does." : "The kept report counts until a finance manager chooses. Nothing closes this conflict by itself.")}
          {!open && data.replaced_by && ` ${tx("A candidate was chosen: it now counts for this version.")}`}
        </p>
        {data.invoiced && <Warn>{tx("This month is already invoiced. A choice here never changes the invoice.")}</Warn>}
        {open && data.newer_version !== null && (
          <Warn role="status">{tx("Version {newer} of this month has already settled the numbers. Another report of version {n} can no longer be used: keep the first report to close the conflict.", { newer: data.newer_version, n: data.report_version })}</Warn>
        )}
      </div>

      <section aria-labelledby="side-by-side" className="flex min-w-0 flex-col gap-4 rounded-xl border border-line p-[22px] max-[640px]:p-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 id="side-by-side" className="m-0 text-[16px] font-semibold text-t1">{tx("Side by side")}</h2>
          {differing > 0 && <span className="text-[13px] text-t3">{differing === 1 ? tx("1 difference") : tx("{n} differences", { n: differing })}</span>}
        </div>
        {!data.totals_visible && <p className="m-0 text-[13px] leading-[1.6] text-t3">{tx("The totals are a client's sales: they are shown only with the business metrics permission as well.")}</p>}
        <Comparison conflict={data} columns={columns} rows={rows} onPick={open && canResolve ? setPicked : undefined} />
      </section>

      {picked && <UseVersion conflict={data} column={picked} close={() => setPicked(null)} />}
    </section>
  );
}
