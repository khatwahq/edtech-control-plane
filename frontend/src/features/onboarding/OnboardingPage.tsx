import { ArrowLeft, Check, Circle, CircleDot } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { PageHeader } from "@/components/crm/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { useBoardText } from "@/pages/designV2/useBoardText";
import { cn } from "@/lib/utils";

import { BrandStep } from "./BrandStep";
import { type OnboardingStep, useGetOnboardingQuery } from "./onboardingApi";

const STATE_TEXT = { done: "Done", current: "Current", next: "Next" } as const;

function StepIcon({ state }: { state: OnboardingStep["state"] }) {
  if (state === "done") return <Check className="h-4 w-4 text-green-600" aria-hidden="true" />;
  if (state === "current") return <CircleDot className="h-4 w-4 text-primary-text" aria-hidden="true" />;
  return <Circle className="h-4 w-4 text-muted-foreground" aria-hidden="true" />;
}

/** The steps of the flow, in order, each done, current or next. Only the live steps can be opened here. */
function StepList({ steps, open, onOpen }: { steps: OnboardingStep[]; open: string; onOpen: (key: string) => void }) {
  const tx = useBoardText();
  return (
    <nav aria-label="Onboarding steps">
      <ol className="space-y-1">
        {steps.map((step, index) => (
          <li key={step.key}>
            <Button type="button" variant="ghost" aria-current={step.key === open ? "step" : undefined} onClick={() => onOpen(step.key)}
              className={cn("h-auto w-full justify-start gap-3 whitespace-normal py-2 text-left", step.key === open && "bg-accent")}>
              <StepIcon state={step.state} />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium">{step.number === undefined ? `${index + 1}. ` : step.number !== null && `${step.number}. `}{step.title}</span>
                <span className="block text-xs font-normal text-muted-foreground">
                  {step.live ? STATE_TEXT[step.state] : "Coming next"}{step.optional && ` · ${tx("Optional")}`}
                </span>
              </span>
            </Button>
          </li>
        ))}
      </ol>
    </nav>
  );
}

function ComingNext({ step }: { step: OnboardingStep }) {
  return (
    <div className="rounded-lg border bg-white p-6">
      <Badge variant="outline">Coming next</Badge>
      <h3 className="mt-3 text-lg font-semibold">{step.title}</h3>
      <p className="mt-1 text-sm text-muted-foreground">{step.hint}. This step is not part of the wizard yet.</p>
      {step.link && (
        <div className="mt-4">
          <p className="mb-2 text-sm">Until then, you can do it on the screen that already exists.</p>
          <Button asChild variant="outline"><Link to={step.link}>Open that screen</Link></Button>
        </div>
      )}
    </div>
  );
}

/** One client's onboarding: the steps on one side, the open step on the other. Resumable: the draft is on the server. */
export function OnboardingPage() {
  const { onboardingId = "" } = useParams();
  const query = useGetOnboardingQuery(onboardingId);
  const [chosen, setChosen] = useState<string | null>(null);
  const detail = query.data;
  const open = chosen ?? detail?.steps.find((step) => step.live && step.state !== "done")?.key ?? "brand";
  const step = detail?.steps.find((item) => item.key === open);

  return (
    <section className="container min-w-0">
      <PageHeader title={detail ? `Onboard ${detail.client.name}` : "Onboard a client"}
        subtitle="Steps to get a new client ready. Your work is saved, so you can leave and come back." />
      <div className="mt-4">
        <Button asChild variant="ghost" className="space-x-2"><Link to="/onboarding"><ArrowLeft className="h-4 w-4" aria-hidden="true" /><span>All onboardings</span></Link></Button>
      </div>
      {query.isError ? (
        <div className="mt-4"><QueryError title="Could not load this onboarding" error={query.error} retry={query.refetch} /></div>
      ) : !detail || !step ? (
        <div className="mt-4 space-y-4" aria-busy="true"><Skeleton className="h-40 w-full" /><Skeleton className="h-64 w-full" /></div>
      ) : (
        <div className="mt-4 grid gap-6 md:grid-cols-4">
          <div className="md:col-span-1"><StepList steps={detail.steps} open={open} onOpen={setChosen} /></div>
          <div className="min-w-0 md:col-span-3">
            <h2 className="mb-4 text-xl font-semibold">{step.title}</h2>
            {step.key === "brand" ? <BrandStep key={detail.id} detail={detail} /> : <ComingNext step={step} />}
          </div>
        </div>
      )}
    </section>
  );
}
