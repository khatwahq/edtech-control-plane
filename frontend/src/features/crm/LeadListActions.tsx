import { useState } from "react";
import { toast } from "sonner";

import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogTitle, AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import type { ApiError } from "@/lib/api/errors";

import { crmErrorText, isStale } from "./codes";
import { type ListAction, type Prospect, useListActionMutation } from "./crmApi";
import { LIST_ACTIONS, PURGE_WORD } from "./listActions";

/**
 * One list action on the leads given (up to 50, all or nothing). A confirmation names what will happen; the permanent
 * delete also asks for the word to be typed (Enter confirms once it matches). The `version` of each lead is the one on
 * screen when the dialog opened; if someone changed one meanwhile the server refuses it and says so.
 */
export function ListActionButton({ action, prospects, onDone, bar = false }: {
  action: ListAction;
  prospects: Pick<Prospect, "id" | "version">[];
  onDone?: () => void;
  /** In the dark selection bar (ghost, white) rather than a page's action bar. */
  bar?: boolean;
}) {
  const words = LIST_ACTIONS[action];
  const Icon = words.icon;
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [versions, setVersions] = useState<Record<string, number>>({});
  const [run, state] = useListActionMutation();
  const noun = prospects.length === 1 ? "lead" : "leads";
  const needsWord = action === "purge";
  const ready = !needsWord || typed.trim().toLowerCase() === PURGE_WORD;

  async function confirm() {
    if (!ready || state.isLoading) return;
    setError(null);
    const items = prospects.map((prospect) => ({ id: prospect.id, version: versions[prospect.id] ?? prospect.version }));
    const result = await run({ action, items, ...(needsWord ? { confirm: typed.trim() } : {}) });
    if (result.error) {
      setError(result.error);
      const current = isStale(result.error) ? (result.error as ApiError).version : undefined;
      if (current !== undefined && items.length === 1) setVersions({ [items[0]!.id]: current });
      return;
    }
    setOpen(false);
    toast.success(words.done(prospects.length, noun));
    onDone?.();
  }

  return (
    <AlertDialog open={open} onOpenChange={(next) => { setError(null); setTyped(""); setVersions({}); setOpen(next); }}>
      <AlertDialogTrigger asChild>
        {bar ? (
          <Button variant="ghost" className="space-x-2 text-white hover:bg-white/10 hover:text-white">
            <Icon className="w-4 h-4" aria-hidden="true" /><span>{words.label}</span>
          </Button>
        ) : (
          <Button variant={words.danger ? "destructive" : "outline"} className="space-x-2">
            <Icon className="w-4 h-4" aria-hidden="true" /><span>{words.label}</span>
          </Button>
        )}
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>{words.title(prospects.length, noun)}</AlertDialogTitle>
        <AlertDialogDescription asChild>
          <div className="space-y-2"><p>{words.body}</p>{prospects.length > 1 && <p>All or nothing: if one cannot be changed, none is.</p>}</div>
        </AlertDialogDescription>
        {needsWord && (
          <div className="mt-3">
            <Field label={`Type ${PURGE_WORD} to confirm`} htmlFor="purge-word">
              <Input id="purge-word" autoComplete="off" value={typed} onChange={(event) => setTyped(event.target.value)}
                onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); void confirm(); } }} />
            </Field>
          </div>
        )}
        <div className="mt-3"><FormError message={error ? crmErrorText(error) : null} /></div>
        <div className="flex flex-col-reverse sm:flex-row sm:justify-end sm:space-x-2">
          <AlertDialogCancel asChild><Button variant="outline">Cancel</Button></AlertDialogCancel>
          <Button variant={words.danger ? "destructive" : "default"} disabled={!ready || state.isLoading} onClick={() => void confirm()}>
            {words.confirm}
          </Button>
        </div>
      </AlertDialogContent>
    </AlertDialog>
  );
}
