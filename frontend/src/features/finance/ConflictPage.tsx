import {
  AlertCircle, ArrowLeft, CalendarDays, CheckCircle, CheckCircle2, Crown, FileWarning, Fingerprint, Hash, KeyRound,
  Receipt, Users, type LucideIcon,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { formatExact, formatMonth } from "@/lib/datetime";
import type { ApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";

import { conflictErrorText, errorCode } from "./codes";
import { formatMinorUnits, short } from "./format";
import { type Conflict, type ConflictSide, KEPT, useGetConflictQuery, useResolveConflictMutation } from "./financeApi";

/** A side of the comparison: the kept report, or candidate N. */
interface Column {
  choice: string;
  title: string;
  side: ConflictSide;
  kept: boolean;
}

const STATE_TEXT: Record<string, string> = {
  accepted: "Counts now",
  superseded: "Superseded by a newer version",
  rejected: "Not used",
  open: "Waiting for a decision",
  chosen: "Chosen",
};

function columnsOf(conflict: Conflict): Column[] {
  return [
    { choice: KEPT, title: "Kept report", side: conflict.kept, kept: true },
    ...conflict.candidates.map((side, index) => ({ choice: side.id, title: `Candidate ${index + 1}`, side, kept: false })),
  ];
}

interface Row {
  key: string;
  label: string;
  icon: LucideIcon;
  values: string[];
}

/** The compared fields, one row each; a total row per (currency, method) any side carries. */
function rowsOf(columns: Column[], totalsVisible: boolean): Row[] {
  const rows: Row[] = [
    { key: "received", label: "Received (Cairo)", icon: CalendarDays, values: columns.map((c) => formatExact(c.side.received_at)) },
    { key: "signer", label: "Signed by key", icon: KeyRound, values: columns.map((c) => short(c.side.signed_by)) },
    { key: "sha", label: "Payload SHA-256", icon: Fingerprint, values: columns.map((c) => short(c.side.payload_sha256)) },
  ];
  if (!totalsVisible) return rows;
  const keys = [...new Set(columns.flatMap((c) => (c.side.totals ?? []).map((t) => `${t.currency} · ${t.method}`)))].sort();
  for (const key of keys) {
    const values = columns.map((c) => {
      const total = (c.side.totals ?? []).find((t) => `${t.currency} · ${t.method}` === key);
      return total ? `${formatMinorUnits(total.paid_minor, total.exponent)} (${total.paid_count} paid)` : "—";
    });
    rows.push({ key: `total:${key}`, label: key, icon: Receipt, values });
  }
  return rows;
}

const differs = (row: Row) => new Set(row.values).size > 1;

function StatusBadge({ open }: { open: boolean }) {
  return open ? (
    <Badge className="bg-amber-100 text-amber-800 border-amber-200 hover:bg-amber-100">
      <AlertCircle className="h-3 w-3 mr-1" aria-hidden="true" />Open
    </Badge>
  ) : (
    <Badge className="bg-green-100 text-green-800 border-green-200 hover:bg-green-100">
      <CheckCircle2 className="h-3 w-3 mr-1" aria-hidden="true" />Resolved
    </Badge>
  );
}

function Stat({ icon: Icon, tone, label, children }: { icon: LucideIcon; tone: string; label: string; children: ReactNode }) {
  return (
    <Card>
      <CardContent className="p-4">
        <div className="flex items-center gap-3">
          <div className={cn("p-2 rounded-lg", tone)}><Icon className="h-5 w-5" aria-hidden="true" /></div>
          <div>
            <p className="text-sm text-gray-500">{label}</p>
            <p className="text-xl font-semibold">{children}</p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

/**
 * The confirm step (the Deal CRM's MergeDialog): the version picked, what changes, and Confirm. The server then asks
 * for the step-up (the panel's StepUpDialog) and answers; a refusal is said here in words, each 409 in its own.
 */
function UseVersionDialog({ conflict, column, close }: { conflict: Conflict; column: Column; close: () => void }) {
  const [resolve, state] = useResolveConflictMutation();
  const [error, setError] = useState<unknown>(null);
  const others = conflict.candidates.filter((side) => side.id !== column.choice && side.state === "open").length;

  async function confirm() {
    setError(null);
    const result = await resolve({ id: conflict.id, choice: column.choice, version: conflict.version });
    if (result.error) { setError(result.error); return; }
    toast.success(column.kept ? "Conflict resolved: the kept report still counts." : "Conflict resolved: the chosen report now counts.");
    close();
  }

  const code = errorCode(error);
  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <DialogContent className="max-w-[95vw] sm:max-w-2xl max-h-[95vh] overflow-y-auto p-0">
        <div className="sticky top-0 z-10 bg-white border-b px-6 py-4">
          <DialogHeader>
            <DialogTitle className="text-xl flex items-center gap-2">
              <span>Use this version?</span>
              <Badge variant="outline" className="bg-amber-50 text-amber-600 border-amber-200">{column.title}</Badge>
            </DialogTitle>
            <DialogDescription>
              {conflict.client.name}, {formatMonth(conflict.period)}, version {conflict.report_version}.
            </DialogDescription>
          </DialogHeader>
        </div>
        <div className="px-6 py-4 space-y-4">
          <div className="bg-gradient-to-r from-primary/5 to-primary/10 rounded-xl p-4 border border-primary/20">
            <div className="flex items-center gap-2 mb-3">
              <CheckCircle className="h-5 w-5 text-primary" aria-hidden="true" />
              <h4 className="text-sm font-semibold text-gray-900">What happens</h4>
            </div>
            <ul className="list-disc ps-6 space-y-1 text-sm text-gray-700">
              {column.kept ? (
                <li>The kept report stays the one that counts for this month.</li>
              ) : (
                <li>
                  This report (SHA-256 <code dir="ltr">{short(column.side.payload_sha256)}</code>) becomes the one that
                  counts for this version. The kept report is marked “not used” and stays stored.
                </li>
              )}
              {(column.kept ? conflict.candidates.some((side) => side.state === "open") : others > 0) && (
                <li>The other reports are marked “not used” and stay stored.</li>
              )}
              <li>Every alert of this conflict is closed. Your choice is recorded in the audit log.</li>
              {conflict.invoiced && (
                <li className="text-amber-700">
                  This month is already invoiced. The invoice is not changed: decide on a credit note or an adjustment
                  separately.
                </li>
              )}
            </ul>
            <p className="mt-3 text-xs text-gray-500">You will be asked for your authenticator code to confirm.</p>
          </div>
          {error ? (
            <div role="alert" data-code={code}
              className={cn("rounded-xl border p-4 text-sm", code === "conflict_outdated" ? "border-amber-200 bg-amber-50 text-amber-800" : "border-red-200 bg-red-50 text-red-700")}>
              {conflictErrorText(error)}
            </div>
          ) : null}
          <DialogFooter className="gap-2 pt-2 border-t">
            <Button type="button" variant="outline" onClick={close}>
              Cancel
            </Button>
            <Button type="button" onClick={() => void confirm()} disabled={state.isLoading || Boolean(error)}
              className="space-x-2 shadow-lg shadow-primary/20">
              <CheckCircle className="h-4 w-4" aria-hidden="true" />
              <span>{state.isLoading ? "Resolving…" : "Use this version"}</span>
            </Button>
          </DialogFooter>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/**
 * "Resolve conflict" (`/finance/conflicts/<kept report id>`; FQ12, decision 44), the Deal CRM's duplicate case detail:
 * two (or more) reports of one month and version side by side, their differences marked as the CRM marks differing
 * fields, and "Use this version" on each for a finance.manage holder while the conflict is open. Reached from the
 * conflict alert's link; no export, no copy, no print (decision 22).
 */
export function ConflictPage() {
  const { id = "" } = useParams();
  const me = useMe();
  const canResolve = hasPermission(me, "finance.view") && hasPermission(me, "finance.manage");
  const conflict = useGetConflictQuery(id);
  const [picked, setPicked] = useState<Column | null>(null);
  const data = conflict.currentData;

  if (conflict.isError) {
    const missing = (conflict.error as Partial<ApiError>).status === 404;
    return (
      <section className="container my-5">
        <QueryError title={missing ? "This conflict does not exist" : "Could not load this conflict"} error={conflict.error} retry={conflict.refetch} />
      </section>
    );
  }
  if (!data) return <section className="container my-5"><Spinner /></section>;

  const open = data.state === "open";
  const columns = columnsOf(data);
  const rows = rowsOf(columns, data.totals_visible);
  const differing = rows.filter(differs).length;
  const template = { gridTemplateColumns: `minmax(120px, 200px) repeat(${columns.length}, minmax(220px, 1fr))` };
  const outdated = data.newer_version !== null;
  // the report that counts for this version: the kept one while the conflict is open, then the one chosen
  const counting = open ? columns[0]! : columns.find((column) => column.side.state === "chosen" || column.side.state === "accepted") ?? columns[0]!;

  return (
    <section className="container my-5 min-w-0">
      <Link to="/alerts" className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline mb-4">
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />Alerts
      </Link>

      <div className="relative bg-gradient-to-r from-primary to-primary/10 rounded-[20px] h-32 flex justify-start items-center p-10 overflow-hidden">
        <div>
          <h1 className="text-3xl font-medium text-white">Resolve conflict</h1>
          <p className="text-white/70 text-sm mt-1">
            {data.client.name} — {formatMonth(data.period)} — version {data.report_version}
          </p>
        </div>
      </div>

      <Card className="mt-6">
        <CardContent className="p-5">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
            <div className="flex items-center gap-4 flex-wrap">
              <div className="flex items-center gap-2">
                <FileWarning className="h-5 w-5 text-primary" aria-hidden="true" />
                <span className="font-semibold text-xl">Monthly report, version {data.report_version}</span>
              </div>
              <StatusBadge open={open} />
            </div>
            <div className="flex items-center gap-6 text-sm text-gray-500 flex-wrap">
              <span>Client: {data.client.name}</span>
              <span>Month: {formatMonth(data.period)}</span>
            </div>
          </div>
          <p className="mt-4 pt-4 border-t border-gray-100 text-sm text-gray-600">
            {data.candidates.length === 1 ? "Two different reports claim" : `${columns.length} different reports claim`} this
            version: a broken agent or a forged report.{" "}
            {open ? "The kept report counts until a finance manager chooses. Nothing closes this conflict by itself." : "A finance manager has chosen the report that counts."}
          </p>
          {data.invoiced && (
            <p className="mt-2 text-sm text-amber-700">This month is already invoiced. A choice here never changes the invoice.</p>
          )}
          {open && outdated && (
            <div role="status" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
              Version {data.newer_version} of this month has already settled the numbers. Another report of version{" "}
              {data.report_version} can no longer be used: keep the first report to close the conflict.
            </div>
          )}
          {!open && data.replaced_by && (
            <p className="mt-2 text-sm text-gray-600">A candidate was chosen: it now counts for this version.</p>
          )}
        </CardContent>
      </Card>

      <div className="mt-6 grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Stat icon={Users} tone="bg-primary/10 text-primary" label="Reports compared">{columns.length}</Stat>
        <Stat icon={Crown} tone="bg-green-100 text-green-600" label={open ? "Kept report" : "Counts now"}>#{short(counting.side.payload_sha256)}</Stat>
        <Stat icon={Hash} tone="bg-amber-100 text-amber-600" label="Differing fields">{differing}</Stat>
      </div>

      <div className="mt-6 mb-8">
        <CardHeader className="px-0 pt-0">
          <CardTitle className="text-lg flex items-center gap-2">
            <Users className="h-5 w-5 text-gray-500" aria-hidden="true" />Side by side
            {differing > 0 && (
              <Badge variant="outline" className="bg-amber-50 text-amber-600 border-amber-200">
                {differing} {differing === 1 ? "difference" : "differences"}
              </Badge>
            )}
          </CardTitle>
        </CardHeader>
        {!data.totals_visible && (
          <p className="mb-3 text-sm text-gray-500">
            The totals are a client's sales: they are shown only with the business metrics permission as well.
          </p>
        )}
        <p className="mb-2 text-xs text-gray-500 lg:hidden">Scroll sideways to see every report and its button.</p>
        <div className="border rounded-xl overflow-x-auto bg-white">
          <div className="grid divide-x bg-gray-50 border-b" style={template}>
            <div className="p-3" />
            {columns.map((column) => (
              <div key={column.choice} className="p-3">
                <div className={cn("rounded-xl p-4 border-2", column === counting ? "border-primary bg-primary/5" : "border-gray-200 bg-white")}>
                  <div className="flex items-center gap-3 mb-3">
                    {column === counting ? <Crown className="h-6 w-6 text-yellow-500" aria-hidden="true" /> : <div className="w-6 h-6 rounded-full bg-gray-300" aria-hidden="true" />}
                    <div className="flex-1 min-w-0">
                      <h3 className="font-bold text-gray-900 truncate">{column.title}</h3>
                      <p className="text-xs text-gray-500">{STATE_TEXT[column.side.state] ?? column.side.state}</p>
                    </div>
                  </div>
                  {open && canResolve && (column.kept || column.side.state === "open") && (
                    <Button type="button" variant="secondary" onClick={() => setPicked(column)} disabled={outdated && !column.kept}
                      aria-label={`Use this version: ${column.title}`}
                      className="w-full hover:bg-primary hover:text-white">
                      Use this version
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
          <div className="divide-y" role="table" aria-label="Reports side by side">
            {rows.map((row) => {
              const conflicting = differs(row);
              const Icon = row.icon;
              return (
                <div key={row.key} role="row" data-differs={conflicting || undefined}
                  className={cn("grid divide-x", conflicting && "bg-amber-50/30")} style={template}>
                  <div role="rowheader" className="p-3 bg-gray-50/50 flex items-center gap-2">
                    <span className="text-gray-400"><Icon className="h-4 w-4" aria-hidden="true" /></span>
                    <span className="text-sm font-medium text-gray-600">{row.label}</span>
                    {conflicting && <span className="text-amber-500 text-xs" aria-label="differs">⚠</span>}
                  </div>
                  {row.values.map((value, index) => (
                    <div role="cell" key={columns[index]!.choice} className={cn("p-3", conflicting && "bg-amber-50/20")}>
                      <p className={cn("text-sm tabular-nums", value === "—" ? "text-gray-400 italic" : "text-gray-900")} dir="ltr">{value}</p>
                    </div>
                  ))}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {picked && <UseVersionDialog conflict={data} column={picked} close={() => setPicked(null)} />}
    </section>
  );
}
