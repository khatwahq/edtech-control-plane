import { ChevronRight, RefreshCw } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { DateText } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExactIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { pollErrorSentence } from "./pollErrors";
import { useCheckReleasesNowMutation, useGetPollStateQuery } from "./releasesApi";

/** Seconds left until `until`, ticking once a second while there are any. */
function useCountdown() {
  const [until, setUntil] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (until <= Date.now()) return;
    const timer = setInterval(() => {
      setNow(Date.now());
      if (Date.now() >= until) clearInterval(timer);
    }, 1000);
    return () => clearInterval(timer);
  }, [until]);
  return {
    left: Math.max(0, Math.ceil((until - now) / 1000)),
    start(seconds: number) {
      const at = Date.now();
      setNow(at);
      setUntil(at + seconds * 1000);
    },
  };
}

/** How the panel's own check for new releases goes. Closed until asked for, and open by itself while the check fails. */
export function ReleaseChecks() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const poll = useGetPollStateQuery();
  const state = poll.currentData;
  const failing = Boolean(state?.last_error_code);
  const [chosen, setChosen] = useState<boolean | null>(null);
  const open = chosen ?? (failing || poll.isError);
  const when = (value: string | null) => (value ? <DateText>{formatExactIn(value, language)}</DateText> : fill("Never"));
  return (
    <section aria-label={fill("Release checks")} className="rounded-xl border border-line">
      <Button variant="bare" size="bare" aria-expanded={open} onClick={() => setChosen(!open)} className="flex w-full items-center justify-start gap-2.5 whitespace-normal rounded-xl px-4 py-3 text-start">
        <ChevronRight aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5 flex-none text-t3", open ? "rotate-90" : "rtl:-scale-x-100")} />
        <span className="flex-none text-[13.5px] font-medium text-t1 ar:text-[14px]">{fill("Technical details")}</span>
        <span className={cn("ms-auto text-end text-[12.5px] font-normal", failing ? "text-warn-text" : "text-t3")}>{fill(failing ? "The last check for new releases failed" : "The check for new releases")}</span>
      </Button>
      {open && (
        <div className="flex flex-col gap-3.5 border-t border-line p-4">
          {poll.isError ? <FormError message={fill(describeApiError(poll.error))} /> : state && (
            <>
              {failing && <p className="m-0 text-[13px] leading-[1.65] text-warn-text">{fill(pollErrorSentence(state.last_error_code) ?? "The last check failed.")}</p>}
              <dl className="m-0 grid grid-cols-1 gap-x-6 min-[400px]:grid-cols-2 gap-y-3.5 min-[1000px]:grid-cols-4">
                <Fact label={fill("Last check that worked")}>{when(state.last_success_at)}</Fact>
                <Fact label={fill("Last check")}>{when(state.last_attempt_at)}</Fact>
                <Fact label={fill("Failures in a row")}>{state.consecutive_failures}</Fact>
                <Fact label={fill("Releases found")}>{state.releases_seen}</Fact>
              </dl>
            </>
          )}
          {hasPermission(me, "releases.manage") && <CheckNow />}
        </div>
      )}
    </section>
  );
}

export function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <div className="flex min-w-0 flex-col gap-0.5"><dt className="text-[12px] text-t3">{label}</dt><dd className="m-0 break-words text-[13px] font-medium text-t1">{children}</dd></div>;
}

function CheckNow() {
  const fill = useFilledBoardText();
  const [check, state] = useCheckReleasesNowMutation();
  const [error, setError] = useState<string | null>(null);
  const cooldown = useCountdown();

  async function run() {
    setError(null);
    const result = await check();
    if (!result.error) {
      const { new: added, alerts } = result.data;
      toast.success([fill(added ? "New releases found: {n}." : "Checked. Nothing new.", { n: added }), alerts > 0 && fill("Releases that are not safe: {n}.", { n: alerts })].filter(Boolean).join(" "));
      return;
    }
    const failure = result.error as Partial<ApiError>;
    if (failure.status === 429) {
      // The server's cooldown: wait as long as it says (60 s if it did not say), no automatic retry.
      cooldown.start(failure.retry_after ?? 60);
      return;
    }
    setError(fill(pollErrorSentence(failure.code) ?? describeApiError(failure)));
  }

  const waiting = cooldown.left > 0;
  return (
    <div className="flex flex-col items-start gap-2">
      <Button variant="secondary" loading={state.isLoading} disabled={waiting} onClick={() => void run()}>
        <RefreshCw aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{waiting ? fill("Check again in {n} s", { n: cooldown.left }) : fill("Check now")}
      </Button>
      {waiting && <p role="status" className="m-0 text-[12px] text-t3">{fill("It was checked a moment ago.")}</p>}
      <FormError message={error} />
    </div>
  );
}
