import { useBlocker } from "react-router";

import { AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

/**
 * Asks before unsaved changes are lost: while `dirty`, on the way to another page, by a link or the browser's Back.
 * `step` is a step inside the page that would lose them too, waiting for the answer; `onStay` forgets it.
 */
export function LeaveQuestion({ dirty, text, step, onStay }: { dirty: boolean; text: string; step?: (() => void) | null; onStay?: () => void }) {
  const fill = useFilledBoardText();
  const leaving = useBlocker(({ currentLocation, nextLocation }) => dirty && nextLocation.pathname !== currentLocation.pathname);
  if (!step && leaving.state !== "blocked") return null;
  return (
    <AlertDialog open onOpenChange={(open) => { if (!open) { onStay?.(); leaving.reset?.(); } }}>
      <AlertDialogContent>
        <AlertDialogTitle>{fill("Leave without saving?")}</AlertDialogTitle>
        <AlertDialogDescription>{text}</AlertDialogDescription>
        <AlertDialogFooter>
          <AlertDialogCancel asChild><Button variant="ghost">{fill("Keep editing")}</Button></AlertDialogCancel>
          <Button variant="dangerConfirm" onClick={() => { if (leaving.state === "blocked") leaving.proceed(); else step?.(); }}>{fill("Leave without saving")}</Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
