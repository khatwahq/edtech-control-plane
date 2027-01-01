import { ClipboardList } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { ListHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { initialsOf } from "@/features/fleet/hub/hubData";
import { useT } from "@/i18n";
import { formatInstantDayIn } from "@/lib/datetime";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { brandRefusal } from "./brandProblems";
import { type OnboardingSummary, useGetOnboardingClientsQuery, useGetOnboardingsQuery, useStartOnboardingMutation } from "./onboardingApi";
import { STEP_WORDS } from "./wizardSteps";

function StartForm() {
  const tx = useBoardText();
  const { language } = useT();
  const clients = useGetOnboardingClientsQuery();
  const [start, state] = useStartOnboardingMutation();
  const navigate = useNavigate();
  const [client, setClient] = useState("");
  const [error, setError] = useState<string | null>(null);
  const options = (clients.data?.results ?? []).map((item) => ({ value: item.id, label: item.name }));

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!client || state.isLoading) return;
    setError(null);
    const result = await start({ client });
    if ("error" in result && result.error) setError(brandRefusal(result.error, tx, language));
    else navigate(`/onboarding/${result.data.id}`);
  }

  return (
    <form onSubmit={(event) => void submit(event)} aria-label={tx("Set up a new client")} className="flex flex-col gap-3 rounded-xl border border-line p-[18px]">
      <div className="flex flex-col gap-0.5"><h2 className="m-0 text-[14.5px] font-semibold text-t1">{tx("Set up a new client")}</h2><p className="m-0 text-[12.5px] text-t3">{tx("Twelve steps, from the contract to the first deploy. You can stop and come back.")}</p></div>
      {clients.isError ? <QueryError title={tx("The clients could not be loaded.")} error={clients.error} retry={clients.refetch} />
        : clients.data && options.length === 0 ? <p className="m-0 text-[13px] text-t2">{tx("Every client already has a setup. Add the new client first, from a lead or on the Clients page, then come back.")}</p>
          : (
            <div className="flex flex-wrap items-center gap-2">
              <SelectField value={client} onValueChange={setClient} disabled={!clients.data} aria-label={tx("Client")} className="w-[300px] max-w-full" options={[{ value: "", label: tx("Choose a client to set up"), disabled: true }, ...options]} />
              <Button type="submit" disabled={!client || state.isLoading}>{tx("Start the setup")}</Button>
            </div>
          )}
      <FormError message={error} />
    </form>
  );
}

function SetupRow({ row }: { row: OnboardingSummary }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const ready = row.steps_done === row.steps_total;
  const at = row.resume_step ? STEP_WORDS[row.resume_step]?.name : undefined;
  return (
    <li className="flex flex-wrap items-center gap-3 border-t border-line px-[18px] py-3.5 first:border-t-0">
      <span aria-hidden="true" className="flex size-9 flex-none items-center justify-center rounded-[10px] bg-soft text-[12.5px] font-semibold text-t2">{initialsOf(row.client.name)}</span>
      <span className="flex min-w-0 flex-1 basis-[200px] flex-col gap-0.5">
        <span className="flex min-w-0 items-center gap-2"><span dir="auto" className="truncate text-[14px] font-medium text-t1">{row.client.name}</span>{ready && <StatusBadge dot tone="ok">{tx("Ready")}</StatusBadge>}</span>
        <span className="text-[12.5px] text-t3">{ready ? `${tx("Every step is done.")} · ` : at ? `${fill("Now at: {step}", { step: tx(at) })} · ` : ""}{fill("last change {day}", { day: formatInstantDayIn(row.updated_at, language) })}</span>
      </span>
      <span className="flex w-[170px] flex-col gap-1.5 max-[640px]:w-full">
        <span className="text-[12px] text-t3">{fill("{done} of {total} steps", { done: row.steps_done, total: row.steps_total })}</span>
        <span aria-hidden="true" className="flex h-1.5 overflow-hidden rounded-full bg-soft"><span className="rounded-full bg-primary" style={{ width: `${(100 * row.steps_done) / Math.max(1, row.steps_total)}%` }} /></span>
      </span>
      <Button asChild variant="secondary" className="min-w-[76px]"><Link to={`/onboarding/${row.id}`} aria-label={fill(ready ? "Open {name}" : "Continue {name}", { name: row.client.name })}>{ready ? tx("Open the setup") : tx("Continue")}</Link></Button>
    </li>
  );
}

/** "Client setup": every client being set up, each opened where it was left, and a form to start one for a client that has none. */
export function OnboardingListPage() {
  const tx = useBoardText();
  const list = useGetOnboardingsQuery();
  const rows = list.data?.results;
  return (
    <section className="container flex min-w-0 flex-col gap-6">
      <ListHeader title={tx("Client setup")} count={rows?.length} />
      <StartForm />
      {list.isError ? <QueryError title={tx("The setups could not be loaded")} error={list.error} retry={list.refetch} />
        : !rows ? <div role="status" aria-label={tx("Loading the setups…")} className="flex flex-col gap-3">{[1, 2].map((key) => <Skeleton aria-hidden key={key} className="h-16 w-full rounded-xl" />)}</div>
          : rows.length === 0 ? <EmptyState icon={ClipboardList} title={tx("No client is being set up")} description={tx("Choose a client above to start.")} />
            : <ul aria-label={tx("Client setup")} className="m-0 flex list-none flex-col rounded-xl border border-line p-0">{rows.map((row) => <SetupRow key={row.id} row={row} />)}</ul>}
    </section>
  );
}
