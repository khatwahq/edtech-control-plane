import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { Code } from "@/features/fleet/sheetParts";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { LOST, type LostRead } from "./serverKeysText";

/** The answer of a request never came: what is known of it, and the one way on when it could not be read again. */
export function LostNote({ read, said, busy, stuck, seen, lookAgain }: {
  read: LostRead;
  /** Said in place of the sentence of `read`. */
  said?: string;
  busy: boolean;
  /** What is said when the read after it failed too. */
  stuck: string;
  /** The fingerprint of a key that may be the one that was sent. */
  seen?: string | null;
  lookAgain: () => void;
}) {
  const fill = useFilledBoardText();
  return (
    <div className="flex flex-col items-start gap-2 ar:[&>code]:text-end">
      <FormError message={said ?? fill(LOST[read])} />
      {seen && <Code>{seen}</Code>}
      {read === "failed" && (
        <>
          <span className="text-[12.5px] leading-[1.7] text-t2">{fill(stuck)}</span>
          <Button type="button" variant="secondary" size="compact" disabled={busy} onClick={lookAgain}>{fill("Read again")}</Button>
        </>
      )}
    </div>
  );
}
