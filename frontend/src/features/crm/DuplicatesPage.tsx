import { Copy, ScanSearch } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { PageHeader } from "@/components/crm/PageHeader";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { formatInstantDay } from "@/lib/datetime";

import { crmErrorText } from "./codes";
import {
  type DuplicateCase, type DuplicateDecision, useGetAssigneesQuery, useGetCrmOptionsQuery, useGetDuplicateCasesQuery,
  useResolveDuplicateMutation, useScanDuplicatesMutation,
} from "./crmApi";
import { StageBadge } from "./look";

/** Give every lead of a case to one person (the `crm.assign` rules apply on the server too). */
function ReassignDialog({ item }: { item: DuplicateCase }) {
  const [open, setOpen] = useState(false);
  const [person, setPerson] = useState("");
  const [error, setError] = useState<unknown>(null);
  const people = useGetAssigneesQuery(undefined, { skip: !open }).currentData?.results ?? [];
  const [resolve, state] = useResolveDuplicateMutation();
  async function submit() {
    setError(null);
    const result = await resolve({ id: item.id, version: item.version, resolution: "reassign", assignee: person });
    if (result.error) { setError(result.error); return; }
    setOpen(false);
    toast.success("Case decided: every lead now belongs to that person.");
  }
  return (
    <Dialog open={open} onOpenChange={(next) => { setError(null); setPerson(""); setOpen(next); }}>
      <DialogTrigger asChild><Button variant="outline">Give all to one person</Button></DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[460px]">
          <DialogHeader><DialogTitle>Give all these leads to one person</DialogTitle></DialogHeader>
          <DialogDescription>The leads stay separate and go back to the work lists, all with the person you choose.</DialogDescription>
          <LabeledSelect label="Assign to" value={person} onValueChange={setPerson}
            options={[{ value: "", label: "Choose a person" }, ...people.map((candidate) => ({ value: candidate.id, label: candidate.name }))]} />
          <FormError message={error ? crmErrorText(error) : null} />
          <DialogFooter>
            <Button disabled={!person || state.isLoading} onClick={() => void submit()}>Give them all</Button>
          </DialogFooter>
        </DialogContent>
      )}
    </Dialog>
  );
}

function CaseCard({ item, canAssign }: { item: DuplicateCase; canAssign: boolean }) {
  const stages = useGetCrmOptionsQuery().currentData?.stages;
  const [keep, setKeep] = useState(item.primary_id ?? item.leads[0]?.id ?? "");
  const [resolve] = useResolveDuplicateMutation();
  const decide = (decision: DuplicateDecision) => (version: number) => resolve({ id: item.id, version, ...decision });
  const chosen = item.leads.find((lead) => lead.id === keep);
  return (
    <li className="rounded-lg border border-gray-200 bg-white p-4">
      <p className="mb-3 text-sm text-gray-600">
        {item.leads.length} leads share one phone number. The oldest stays in the lists; the others wait here until you decide.
      </p>
      <div role="radiogroup" aria-label="The lead to keep" className="divide-y divide-gray-100">
        {item.leads.map((lead) => (
          <label key={lead.id} className="flex cursor-pointer flex-wrap items-center gap-3 py-2">
            <input type="radio" name={`keep-${item.id}`} value={lead.id} checked={keep === lead.id} onChange={() => setKeep(lead.id)}
              aria-label={`Keep ${lead.name}`} />
            <span className="min-w-40 font-medium"><Link to={`/crm/leads/${lead.id}`} className="text-primary hover:underline">{lead.name}</Link></span>
            <span className="text-sm text-gray-600">{[lead.brand_name, lead.subject].filter(Boolean).join(", ") || "—"}</span>
            <StageBadge slug={lead.stage} stages={stages} />
            <span className="text-sm text-gray-600">{lead.assignee_name ?? "Unassigned"}</span>
            <span className="text-xs text-gray-500">Added {formatInstantDay(lead.created_at)}{lead.is_primary ? ", the oldest" : ""}</span>
          </label>
        ))}
      </div>
      <div role="toolbar" aria-label="Decide this case" className="mt-4 flex flex-wrap gap-2">
        <ConfirmAction trigger="Keep all separate" size="default" title="Keep these leads separate?" confirmLabel="Keep separate"
          success="Case decided: the leads stay separate." version={item.version} describe={crmErrorText}
          description={<p>They are different people or businesses. All of them go back to the work lists as they are.</p>}
          run={decide({ resolution: "keep_separate" })} />
        <ConfirmAction trigger="Keep selected, delete the others" size="default" title={`Keep ${chosen?.name ?? "this lead"} and delete the others?`}
          confirmLabel="Keep and delete the others" success="Case decided: the others moved to Deleted." danger version={item.version} describe={crmErrorText}
          description={<p>The other leads move to the Deleted list, where someone with permission can restore them. Nothing is deleted for good.</p>}
          run={decide({ resolution: "merge", primary_id: keep })} />
        {item.leads.length > 1 && (
          <ConfirmAction trigger="Delete selected" size="default" title={`Delete ${chosen?.name ?? "this lead"}?`}
            confirmLabel="Delete" success="Lead moved to Deleted." danger version={item.version} describe={crmErrorText}
            description={<p>It moves to the Deleted list and can be restored. The case stays open while two or more leads remain.</p>}
            run={decide({ resolution: "delete", lead_ids: [keep] })} />
        )}
        {canAssign && <ReassignDialog item={item} />}
      </div>
    </li>
  );
}

/**
 * Duplicate leads (`/crm/duplicates`, docs/design/crm.md §12), the Deal CRM's Duplicate page: one card per phone number
 * shared by several leads, with the decision each case needs, in plain words. A person holding crm.duplicates finds new
 * cases with "Find duplicates". Nothing is ever deleted for good here: a lead the case removes goes to Deleted. No phone
 * number is shown on this page.
 */
export function DuplicatesPage() {
  const me = useMe();
  const canAssign = hasPermission(me, "crm.assign", "all");
  const cases = useGetDuplicateCasesQuery({});
  const [scan, scanning] = useScanDuplicatesMutation();
  const [scanError, setScanError] = useState<unknown>(null);

  async function find() {
    setScanError(null);
    const result = await scan();
    if (result.error) { setScanError(result.error); return; }
    const { cases: opened, leads } = result.data;
    toast.success(leads === 0 ? "No new duplicates found." : `${leads} ${leads === 1 ? "lead" : "leads"} found in ${opened || "existing"} ${opened === 1 ? "case" : "cases"}.`);
  }

  const rows = cases.currentData?.results ?? [];
  return (
    <section className="container min-w-0">
      <PageHeader title="Duplicate leads" />
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-sm text-gray-600">Leads that share a phone number. Decide each case: keep them apart, or keep one and delete the rest.</p>
        <Button className="space-x-2" disabled={scanning.isLoading} onClick={() => void find()}>
          <ScanSearch className="h-4 w-4" aria-hidden="true" /><span>{scanning.isLoading ? "Looking…" : "Find duplicates"}</span>
        </Button>
      </div>
      <FormError message={scanError ? crmErrorText(scanError) : null} />
      <div className="mt-4">
        {cases.isError ? <QueryError title="Could not load the duplicate cases" error={cases.error} retry={cases.refetch} />
          : !cases.currentData ? <Spinner />
            : rows.length === 0 ? <EmptyState icon={Copy} title="No duplicate leads" description="When two leads share a phone number, the case shows here. Press Find duplicates to check now." />
              : <ul aria-label="Duplicate cases" className="space-y-4">{rows.map((item) => <CaseCard key={item.id} item={item} canAssign={canAssign} />)}</ul>}
      </div>
    </section>
  );
}
