import { ClipboardList } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { PageHeader } from "@/components/crm/PageHeader";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatInstantDay } from "@/lib/datetime";

import { useGetOnboardingClientsQuery, useGetOnboardingsQuery, useStartOnboardingMutation } from "./onboardingApi";

function StartForm() {
  const clients = useGetOnboardingClientsQuery();
  const [start, state] = useStartOnboardingMutation();
  const navigate = useNavigate();
  const [client, setClient] = useState("");
  const [error, setError] = useState<string | null>(null);
  const options = (clients.data?.results ?? []).map((item) => ({ value: item.id, label: `${item.name} (${item.slug})` }));

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!client || state.isLoading) return;
    setError(null);
    const result = await start({ client });
    if ("error" in result && result.error) setError(describeApiError(result.error));
    else navigate(`/onboarding/${result.data.id}`);
  }

  return (
    <form onSubmit={(event) => void submit(event)} aria-label="Start an onboarding" className="space-y-4 rounded-lg border bg-white p-5">
      <h2 className="text-lg font-semibold">Start a new onboarding</h2>
      {options.length === 0 && !clients.isLoading ? (
        <p className="text-sm text-muted-foreground">Every client already has an onboarding. Add the new client first (from a lead, or on the Clients page), then come back.</p>
      ) : (
        <>
          <Field label="Client" hint="Pick the client you are setting up. One onboarding per client.">
            <SelectField value={client} onValueChange={setClient} aria-label="Client" options={[{ value: "", label: "Choose a client" }, ...options]} />
          </Field>
          <FormError message={error} />
          <Button type="submit" disabled={!client || state.isLoading}>Start onboarding</Button>
        </>
      )}
    </form>
  );
}

/** "Onboard a client": the onboardings in progress, resumable, and a form to start one for a client that has none. */
export function OnboardingListPage() {
  const list = useGetOnboardingsQuery();
  const rows = list.data?.results;
  return (
    <section className="container min-w-0">
      <PageHeader title="Onboard a client" sentenceCase subtitle="Get a new client ready, one step at a time. Pick up where you left off." />
      <div className="mt-6 grid gap-6 md:grid-cols-3">
        <div className="min-w-0 md:col-span-2">
          <h2 className="mb-3 text-lg font-semibold">In progress</h2>
          {list.isError ? (
            <QueryError title="Could not load the onboardings" error={list.error} retry={list.refetch} />
          ) : !rows ? (
            <div className="space-y-3" aria-busy="true">{[1, 2].map((key) => <Skeleton key={key} className="h-20 w-full" />)}</div>
          ) : rows.length === 0 ? (
            <EmptyState icon={ClipboardList} title="Nothing in progress" description="Start an onboarding for a client to see it here." />
          ) : (
            <ul className="space-y-3">
              {rows.map((row) => (
                <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-white p-4">
                  <div className="min-w-0">
                    <p className="truncate font-medium">{row.client.name}</p>
                    <p className="text-sm text-muted-foreground">
                      {row.steps_done} of {row.steps_total} steps done · {row.brand_done ? "Brand finished" : "Brand in progress"} · updated {formatInstantDay(row.updated_at)}
                    </p>
                  </div>
                  <Button asChild><Link to={`/onboarding/${row.id}`} aria-label={`Continue ${row.client.name}`}>Continue</Link></Button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="md:col-span-1"><StartForm /></div>
      </div>
    </section>
  );
}
