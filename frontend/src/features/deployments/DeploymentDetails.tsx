import { Check, ChevronRight, Minus, TriangleAlert, X } from "lucide-react";
import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/button";
import { DateText, Mono } from "@/features/finance/expenses/bits";
import { Fact } from "@/features/releases/ReleaseChecks";
import { useT } from "@/i18n";
import { formatExactIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { describeCodeIn, warningIn } from "./codes";
import type { Deployment } from "./deploymentsApi";
import { StepList } from "./parts";

/**
 * The pre-checks of WORKFLOWS.md §2.2 as a checklist (deployments.prechecks, in its order). A deployment exists only
 * once every check passed at the request; a later refusal (at confirmation, at the run, or the worker's re-check) is
 * recorded in `refusal` and marks its own line.
 */
const CHECKS: {
  name: string;
  codes: string[];
  skip?: (row: Deployment) => string | null;
  /** A pre-check warning the deployment went ahead with: shown instead of a pass (GAP 9). */
  warn?: (row: Deployment) => string | null;
}[] = [
  { name: "The client may receive updates", codes: ["client_archived", "client_suspended", "support_ended_policy_stop"] },
  { name: "Your deploy permission for the client's stage", codes: ["permission_denied", "live_gate_closed", "reader_required"] },
  {
    name: "The release is available, mirrored, built for the client and within the pin",
    codes: ["release_not_available", "release_not_mirrored", "release_not_built_for_client", "above_pin"],
  },
  { name: "The server is the client's and in service", codes: ["server_not_of_client", "server_archived", "server_state"] },
  { name: "The SSH channel can be used (host key, no hold, a deploy key)", codes: ["host_key_not_pinned", "host_hold", "no_ssh_key"] },
  {
    name: "The release is newer than what the server runs",
    codes: ["version_unknown", "same_version", "downgrade"],
    skip: (row) => (row.kind === "reconcile" ? "Not checked for a reconcile: it re-runs the same target." : row.kind === "first" ? "First deploy: the server runs no version yet." : null),
  },
  {
    name: "The server is up and has a fresh nightly backup",
    codes: ["server_down", "backup_stale"],
    skip: (row) => (row.kind === "reconcile" ? "Not checked for a reconcile (deploy.sh backs up before it migrates)." : row.kind === "first" ? "First deploy: nothing runs and there is no data yet." : null),
    warn: (row) => (row.kind !== "reconcile" && row.backup_unverified_no_agent ? "backup_unverified_no_agent" : null),
  },
  {
    name: "The client's features file (when the release gates modules)",
    codes: ["features_file_not_confirmed"],
    skip: (row) => (row.kind === "reconcile" ? "Not checked for a reconcile (checked for the original)." : null),
  },
  {
    name: "No other deployment of the client or the server is in progress",
    codes: ["client_busy", "server_busy"],
    skip: (row) => (row.kind === "reconcile" ? "Not checked for a reconcile (it runs beside the deployment it settles)." : null),
  },
];

const LOOK = {
  passed: { icon: Check, tone: "text-ok-text", text: "text-t3", word: "Check passed" },
  failed: { icon: X, tone: "text-bad", text: "text-bad", word: "Check failed" },
  warning: { icon: TriangleAlert, tone: "text-warn-text", text: "text-warn-text", word: "Check with a warning" },
  skipped: { icon: Minus, tone: "text-t3", text: "text-t3", word: "Check not needed" },
};

function CheckLine({ status, name, detail }: { status: keyof typeof LOOK; name: string; detail?: string }) {
  const fill = useFilledBoardText();
  const { icon: Icon, tone, text, word } = LOOK[status];
  return (
    <li className="flex items-start gap-2.5 px-3.5 py-2.5 text-[13px] leading-[1.6]">
      <Icon aria-hidden="true" strokeWidth={2} className={cn("mt-1 size-3.5 flex-none", tone)} />
      <div className="min-w-0">
        <p className="m-0 text-t1">{fill(name)}<span className="sr-only">: {fill(word)}</span></p>
        {detail && <p className={cn("m-0 text-[12.5px]", text)}>{detail}</p>}
      </div>
    </li>
  );
}

function Checklist({ row }: { row: Deployment }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const refused = (check: (typeof CHECKS)[number]) => Boolean(row.refusal) && check.codes.includes(row.refusal);
  const warnings = CHECKS.filter((check) => !refused(check) && check.warn?.(row)).length;
  return (
    <Part title={fill("Pre-checks")}>
      <p className="m-0 text-[12.5px] leading-[1.65] text-t3">
        {fill(warnings ? "Every check passed when this was asked for, with a warning on: {n}." : "Every check passed when this was asked for.", { n: warnings })} {fill("They run again at the confirmation and just before the run.")}
      </p>
      <ul aria-label={fill("Pre-checks")} className="m-0 list-none divide-y divide-line rounded-lg border border-line p-0">
        {CHECKS.map((check) => {
          const skipped = check.skip?.(row);
          const warned = check.warn?.(row);
          if (refused(check)) return <CheckLine key={check.name} status="failed" name={check.name} detail={describeCodeIn(row.refusal, language)} />;
          if (warned) return <CheckLine key={check.name} status="warning" name={check.name} detail={warningIn(warned, language, row.kind === "first")} />;
          if (skipped) return <CheckLine key={check.name} status="skipped" name={check.name} detail={fill(skipped)} />;
          return <CheckLine key={check.name} status="passed" name={check.name} />;
        })}
        {row.refusal && !CHECKS.some(refused) && <CheckLine status="failed" name="Checked again before the run" detail={describeCodeIn(row.refusal, language)} />}
      </ul>
    </Part>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return <section aria-label={title} className="flex min-w-0 flex-col gap-2.5"><h3 className="m-0 text-[13px] font-semibold text-t1">{title}</h3>{children}</section>;
}

/** What only a technical person asks for (Screens 24 and 25): the checks, both runs' steps and the raw result. Closed until asked for, but `open` for the second person: they approve that plan. */
export function DeploymentDetails({ row, open: first = false }: { row: Deployment; open?: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const [open, setOpen] = useState(first);
  const steps = row.steps ?? [];
  const passed = row.dry_run_result === "dry_run_ok";
  const when = (value: string | null) => (value ? <DateText>{formatExactIn(value, language)}</DateText> : "—");
  return (
    <section aria-label={fill("Technical details")} className="rounded-xl border border-line">
      <Button variant="bare" size="bare" aria-expanded={open} onClick={() => setOpen(!open)} className="flex w-full items-center justify-start gap-2.5 whitespace-normal rounded-xl px-4 py-3 text-start">
        <ChevronRight aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5 flex-none text-t3", open ? "rotate-90" : "rtl:-scale-x-100")} />
        <span className="flex-none text-[13.5px] font-medium text-t1 ar:text-[14px]">{fill("Technical details")}</span>
        <span className="ms-auto text-end text-[12.5px] font-normal text-t3">{fill("The checks and every step")}</span>
      </Button>
      {open && (
        <div className="flex flex-col gap-6 border-t border-line p-4">
          <dl className="m-0 grid grid-cols-1 gap-x-6 gap-y-3.5 min-[400px]:grid-cols-2 min-[1000px]:grid-cols-4">
            <Fact label={fill("Asked for by")}><bdi className="font-sans">{row.requested_by_name || row.requested_by}</bdi></Fact>
            <Fact label={fill("Asked for on")}>{when(row.created_at)}</Fact>
            <Fact label={fill("Run started")}>{when(row.started_at)}</Fact>
            <Fact label={fill("Run ended")}>{when(row.finished_at)}</Fact>
            <Fact label={fill("Exit code")}>{row.exit_status === null ? "—" : <Mono>{row.exit_status}</Mono>}</Fact>
            <Fact label={fill("Runs after it")}>{row.running_version ? <Mono>{row.running_version}</Mono> : fill("Not known")}</Fact>
            <Fact label={fill("Registry password")}>{fill(row.pull_access_revoked === null ? "None was made" : row.pull_access_revoked ? "Closed after the run" : "Not confirmed closed: an alert was raised")}</Fact>
          </dl>
          <div className="grid gap-6 min-[1000px]:grid-cols-2">
            <Checklist row={row} />
            <div className="flex min-w-0 flex-col gap-6">
              <Part title={fill("Dry-run · section")}>
                <p data-dry-run={row.dry_run_result ? (passed ? "passed" : "stopped") : undefined} className={cn("m-0 text-[12.5px] leading-[1.65]", !row.dry_run_result ? "text-t3" : passed ? "text-ok-text" : "text-bad")}>
                  {row.dry_run_result ? describeCodeIn(row.dry_run_result, language) : fill(row.state === "dry_running" ? "It is running on the server now. It changes nothing." : "There was no dry-run.")}
                </p>
                <StepList steps={steps.filter((step) => step.phase === "dry_run")} label={fill("Dry-run steps")} />
              </Part>
              {steps.some((step) => step.phase === "run") && <Part title={fill("The run")}><StepList steps={steps.filter((step) => step.phase === "run")} label={fill("Run steps")} /></Part>}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
