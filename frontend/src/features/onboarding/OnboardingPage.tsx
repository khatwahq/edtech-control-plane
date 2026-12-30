import { Check } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";

import { DetailHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { initialsOf } from "@/features/fleet/hub/hubData";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { BrandDraft } from "./BrandStep";
import { type OnboardingDetail, type OnboardingStep, useGetOnboardingChecksQuery, useGetOnboardingQuery, useKeepStepMutation } from "./onboardingApi";
import { isKeyOnServers, recoveryCheck } from "./recovery";
import { CheckNote, StepBody } from "./WizardStep";
import { STEP_WORDS } from "./wizardSteps";

const wordsOf = (step: OnboardingStep) => STEP_WORDS[step.key] ?? { name: step.title, line: step.hint, title: step.title, happens: step.hint, todo: "" };

/** A step's mark: a tick when the panel's records say it is done, a dot on the open one, an empty ring otherwise. */
function Mark({ done, open }: { done: boolean; open: boolean }) {
  if (done) return <span aria-hidden="true" className="flex size-5 flex-none items-center justify-center rounded-full bg-primary text-primary-foreground"><Check strokeWidth={2.6} className="size-3" /></span>;
  return <span aria-hidden="true" className={cn("flex size-5 flex-none items-center justify-center rounded-full", open ? "border-2 border-primary" : "border-[1.5px] border-line-panel")}>{open && <span className="size-2 rounded-full bg-primary" />}</span>;
}

function StepList({ steps, done, total, open, onOpen }: { steps: OnboardingStep[]; done: number; total: number; open: number; onOpen: (key: string) => void }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  // on a narrow screen the steps are one row: bring the open one into it, never moving the page
  const row = useRef<HTMLOListElement>(null);
  useEffect(() => {
    const frame = row.current?.getBoundingClientRect(), item = row.current?.children[open]?.getBoundingClientRect();
    if (frame && item) row.current!.scrollLeft += item.left + item.width / 2 - (frame.left + frame.width / 2);
  }, [open]);
  return (
    <nav aria-label={tx("Wizard steps")} className="min-w-0 max-w-full rounded-xl border border-line p-2.5 min-[1100px]:w-[300px] min-[1100px]:flex-none">
      <p className="m-0 px-3 pb-2.5 pt-2 text-[12.5px] font-medium text-t3">{fill("Setting up the client · {done} of {total} done", { done, total })}</p>
      <ol ref={row} className="relative m-0 flex list-none gap-0.5 overflow-x-auto p-0 min-[1100px]:flex-col">
        {steps.map((step, index) => {
          const words = wordsOf(step);
          const isOpen = index === open;
          return (
            <li key={step.key} className="max-[1099px]:w-[210px] max-[1099px]:flex-none">
              <Button type="button" variant="bare" size="bare" aria-current={isOpen ? "step" : undefined} onClick={() => onOpen(step.key)}
                className={cn("flex h-full w-full items-start justify-start gap-3 whitespace-normal rounded-[9px] border-0 px-3 py-[9px] text-start hover:bg-soft", isOpen && "bg-blue-tint hover:bg-blue-tint")}>
                <Mark done={step.state === "done"} open={isOpen} />
                <span className="flex min-w-0 flex-col gap-px">
                  <span className={cn("text-[13.5px]", isOpen ? "font-semibold text-t1" : step.state === "done" ? "font-medium text-t1" : "font-medium text-t3")}>{tx(words.name)}{step.state === "done" && <span className="sr-only">, {tx("done")}</span>}</span>
                  <span className="text-[12px] font-normal text-t3">{step.optional && `${tx("Optional")} · `}{tx(words.line)}</span>
                </span>
              </Button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

function Explain({ title, children }: { title: string; children: string }) {
  return <div className="flex flex-col gap-1"><h3 className="m-0 text-[13px] font-semibold text-t1">{title}</h3><p className="m-0 max-w-[720px] text-[13px] leading-[1.7] text-t2">{children}</p></div>;
}

/**
 * Keeps the step the person is on, for the next visit. One request at a time, each with the version the last one gave;
 * of several quick moves only the last is sent. If it is refused nothing is lost: the wizard opens elsewhere next time.
 */
function useKeepPlace(id: string, version: BrandDraft["version"]) {
  const [keep] = useKeepStepMutation();
  const wanted = useRef<string | null>(null);
  const running = useRef(false);
  return useCallback(async (step: string) => {
    wanted.current = step;
    if (running.current) return;
    running.current = true;
    while (wanted.current !== null) {
      const next: string = wanted.current;
      wanted.current = null;
      const result = await keep({ id, step: next, version: version.current });
      if (result.data) version.current = result.data.version;
    }
    running.current = false;
  }, [id, keep, version]);
}

function Wizard({ detail, draft }: { detail: OnboardingDetail; draft: BrandDraft }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { steps } = detail;
  const resume = detail.resume_step ?? steps.find((step) => step.state === "current")?.key ?? steps.at(-1)!.key;
  const [picked, setChosen] = useState<string>(resume);
  // the open step may be gone from a newer answer (the optional video one, once it is switched off): then the one to resume
  const chosen = steps.some((step) => step.key === picked) ? picked : resume;
  const open = Math.max(0, steps.findIndex((step) => step.key === chosen));
  const step = steps[open]!;
  const words = wordsOf(step);
  const checks = useGetOnboardingChecksQuery(detail.id, { pollingInterval: 30_000, refetchOnMountOrArgChange: true });
  const found = checks.currentData?.results.find((row) => row.step === step.key);
  const check = step.key === "recovery_key" ? recoveryCheck(detail, found) : found;
  const keepPlace = useKeepPlace(detail.id, draft.version);
  const [leaving, setLeaving] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);
  useEffect(() => { if (moved.current) heading.current?.focus(); moved.current = false; }, [chosen]);

  async function go(key: string) {
    if (key === chosen || leaving) return;
    if (draft.leave.current) { // the Brand form: what was typed is saved first, and a refusal keeps the person there
      setLeaving(true);
      const kept = await draft.leave.current();
      setLeaving(false);
      if (!kept) return;
    }
    moved.current = true;
    setChosen(key);
    void keepPlace(key);
  }
  const before = steps[open - 1], after = steps[open + 1];
  return (
    <div className="flex flex-col items-stretch gap-6 min-[1100px]:flex-row min-[1100px]:items-start">
      <StepList steps={steps} done={detail.steps_done} total={detail.steps_total} open={open} onOpen={(key) => void go(key)} />
      <section aria-labelledby="wizard-step" className="flex min-w-0 flex-1 flex-col gap-5 rounded-xl border border-line p-6 max-[640px]:p-4">
        <div className="flex flex-col gap-1.5">
          <span className="text-[12.5px] text-t3">{step.optional ? tx("Optional step") : fill("Step {n} of {total}", { n: step.number ?? open + 1, total: detail.steps_total })}</span>
          <h2 id="wizard-step" ref={heading} tabIndex={-1} className="m-0 text-[20px] font-semibold text-t1 outline-none en:tracking-[-0.02em]">{tx(words.title)}</h2>
        </div>
        <div className="flex flex-col gap-3.5 rounded-xl bg-soft p-4"><Explain title={tx("What happens")}>{tx(words.happens)}</Explain>{words.todo && <Explain title={tx("What you do")}>{tx(words.todo)}</Explain>}</div>
        {step.key === "recovery_key" && isKeyOnServers(detail) ? null
          : checks.isError && !(step.key === "recovery_key" && check) ? <p role="alert" className="m-0 text-[13px] text-bad">{tx("The panel could not check this step now.")}</p> : <CheckNote check={check} />}
        <StepBody step={step.key} detail={detail} draft={draft} onStep={(key) => void go(key)} />
        <div className="flex items-center gap-2 border-t border-line pt-[18px]">
          <Button type="button" variant="ghost" disabled={!before || leaving} onClick={() => before && void go(before.key)}>{tx("Back")}</Button>
          <Button type="button" className="ms-auto" disabled={!after || leaving} onClick={() => after && void go(after.key)}>{tx("Continue")}</Button>
        </div>
      </section>
    </div>
  );
}

/**
 * One client's setup, `/onboarding/<id>` (panel v2 boards "Wizard"): the 12 steps, and an optional one where the panel offers it, beside the open one. A step is done when
 * the panel's own records say so, read each time, so nothing here marks a step by hand and any step can be opened.
 */
export function OnboardingPage() {
  const { onboardingId = "" } = useParams();
  const tx = useBoardText();
  const query = useGetOnboardingQuery(onboardingId, { refetchOnMountOrArgChange: true });
  const detail = query.currentData;
  const navigate = useNavigate();
  const version = useRef(0);
  const leave = useRef<(() => Promise<boolean>) | null>(null);
  const draft = useMemo<BrandDraft>(() => ({ version, leave }), []);
  useEffect(() => { version.current = Math.max(version.current, detail?.version ?? 0); }, [detail?.version]);
  if (query.isError && !detail) return <section className="container"><QueryError title={tx("This setup could not be loaded")} error={query.error} retry={query.refetch} /></section>;
  return (
    <section className="container min-w-0">
      <DetailHeader
        crumbs={[{ label: tx("Client setup"), to: "/onboarding" }, { label: detail?.client.name ?? "…" }]}
        avatar={detail ? initialsOf(detail.client.name) : ""}
        title={detail ? <span dir="auto">{detail.client.name}</span> : <Skeleton aria-hidden className="h-7 w-56" />}
        meta={<StatusBadge dot tone="blue">{tx("Setting up")}</StatusBadge>}
        actions={<Button type="button" variant="secondary" onClick={() => navigate("/onboarding")}>{tx("Save and leave")}</Button>}
      />
      <div className="mt-6">
        {detail ? <Wizard key={detail.id} detail={detail} draft={draft} /> : <div role="status" aria-label={tx("Loading the setup…")} className="flex gap-6"><Skeleton aria-hidden className="h-[560px] w-[300px] rounded-xl max-[1099px]:hidden" /><Skeleton aria-hidden className="h-[420px] flex-1 rounded-xl" /></div>}
      </div>
    </section>
  );
}
