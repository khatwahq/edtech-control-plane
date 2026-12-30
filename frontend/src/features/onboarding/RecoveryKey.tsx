import { CircleCheck, CircleDashed } from "lucide-react";

import { useT } from "@/i18n";
import { formatInstantDayIn } from "@/lib/datetime";
import { Mono } from "@/pages/designV2/Board";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { OnboardingDetail } from "./onboardingApi";
import { recoveryOf } from "./recovery";
import { Whole } from "./setupParts";

/**
 * The key by its fingerprint, and what is recorded for each server. It asks for nothing: Prepare adds the key by itself.
 * A server with no day is one not prepared yet, or one prepared before the panel recorded this: the answer does not tell
 * them apart, so the line says only that nothing is recorded, never that the key is missing.
 */
export function RecoveryKey({ detail }: { detail: OnboardingDetail }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const recovery = recoveryOf(detail);
  if (!recovery) return null;
  return (
    <>
      {recovery.servers.length > 0 && (
        <ul aria-label={fill("The key on this client's servers")} className="m-0 flex list-none flex-col gap-2 p-0">
          {recovery.servers.map((server) => {
            const Icon = server.sealed_at ? CircleCheck : CircleDashed;
            return (
              <li key={server.server} className={`flex items-start gap-2.5 rounded-lg px-3.5 py-3 text-[13px] leading-[1.6] ${server.sealed_at ? "bg-ok-tint" : "bg-soft"}`}>
                <Icon aria-hidden="true" strokeWidth={1.75} className={`mt-[3px] size-4 flex-none ${server.sealed_at ? "text-ok-text" : "text-t3"}`} />
                <div className="flex min-w-0 flex-col gap-0.5">
                  <span className="font-medium text-t1">{fill(server.sealed_at ? "The company recovery key was added to this server" : "Not recorded yet for this server")}</span>
                  <span className="flex flex-wrap items-baseline gap-x-2.5 text-t2">
                    <Mono className="whitespace-normal break-all text-[12.5px]">{server.label}</Mono>
                    {server.sealed_at && <time dateTime={server.sealed_at}>{formatInstantDayIn(server.sealed_at, language)}</time>}
                  </span>
                  {server.stored_at && <span className="text-[12.5px] text-t3">{fill("Its locked copy is in the panel since {day}", { day: formatInstantDayIn(server.stored_at, language) })}</span>}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      <div className="flex min-w-0 flex-col gap-1.5">
        <span className="text-[12.5px] font-medium text-t2">{fill("The key's fingerprint")}</span>
        <Whole>{recovery.fingerprint}</Whole>
      </div>
    </>
  );
}
