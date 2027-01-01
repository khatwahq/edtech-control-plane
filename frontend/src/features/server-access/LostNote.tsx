import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { LOST, type LostRead } from "./serverKeysText";

/** The answer of a request never came: what is known of it, and the one way on when it could not be read again. */
export function LostNote({ read, busy, stuck, lookAgain }: {
  read: LostRead;
  busy: boolean;
  /** What is said when the read after it failed too. */
  stuck: string;
  lookAgain: () => void;
}) {
  const fill = useFilledBoardText();
  return (
    <div className="flex flex-col items-start gap-2">
      <FormError message={fill(LOST[read])} />
      {read === "failed" && (
        <>
          <span className="text-[12.5px] leading-[1.7] text-t2">{fill(stuck)}</span>
          <Button type="button" variant="secondary" size="compact" disabled={busy} onClick={lookAgain}>{fill("Read again")}</Button>
        </>
      )}
    </div>
  );
}
