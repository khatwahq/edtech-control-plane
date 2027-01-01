import { Users } from "lucide-react";
import { type ReactNode, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { LabeledSelect } from "@/components/ui/select-field";
import { ColumnsIcon } from "@/features/fleet/ClientsBoard";
import { fieldErrors } from "@/lib/api/errorMessages";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { crmErrorText } from "../codes";
import { type Prospect, type Stage, useBulkAssignMutation, useBulkMoveMutation, useGetAssigneesQuery } from "../crmApi";

const NOBODY = "__none__";
const itemsOf = (leads: Prospect[]) => leads.map(({ id, version }) => ({ id, version }));

function BulkDialog({ icon, button, title, text, label, choices, hint, busy, error, onSave, disabled, why }: {
  icon: ReactNode; button: string; title: string; text: string; label: string; choices: { value: string; label: string; disabled?: boolean }[]; hint: string; busy: boolean;
  error: unknown; onSave: (value: string) => Promise<boolean>; disabled?: boolean; why?: string;
}) {
  const tx = useBoardText();
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const [tried, setTried] = useState(false);
  return (
    <Dialog open={open} onOpenChange={(next) => { setValue(""); setTried(false); setOpen(next); }}>
      <DialogTrigger asChild><Button type="button" variant="secondary" size="compact" disabled={disabled} title={why}>{icon}{button}</Button></DialogTrigger>
      <DialogContent>
        <DialogHeader><DialogTitle>{title}</DialogTitle></DialogHeader>
        <DialogDescription>{text}</DialogDescription>
        <LabeledSelect label={label} value={value} onValueChange={setValue} options={[{ value: "", label: hint, disabled: true }, ...choices]} />
        <FormError message={tried && error ? tx(fieldErrors(error).assignee?.join(" ") ?? crmErrorText(error)) : null} />
        <DialogFooter>
          <Button type="button" variant="ghost" onClick={() => setOpen(false)}>{tx("Cancel")}</Button>
          <Button type="button" disabled={busy || !value} onClick={() => { setTried(true); void onSave(value).then((done) => { if (done) setOpen(false); }); }}>{button}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** The chosen leads to one person (crm.assign), all or nothing. */
export function AssignLeads({ leads, onDone }: { leads: Prospect[]; onDone: () => void }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const people = useGetAssigneesQuery().currentData?.results;
  const [assign, state] = useBulkAssignMutation();
  async function save(value: string) {
    const result = await assign({ assignee: value === NOBODY ? null : value, items: itemsOf(leads) });
    if (result.error) return false;
    toast.success(fill("Assigned: {n}", { n: result.data.assigned }));
    onDone();
    return true;
  }
  return <BulkDialog icon={<Users aria-hidden="true" strokeWidth={1.75} className="size-3.5" />} button={tx("Assign")} title={fill("Assign the chosen leads ({n})", { n: leads.length })} text={tx("Their open follow-ups move with them. If one lead cannot be assigned, none is.")}
    label={tx("Owner · section")} hint={tx(people ? "Choose a person" : "Loading…")} busy={state.isLoading} error={state.error} onSave={save}
    choices={[{ value: NOBODY, label: tx("Unassigned") }, ...(people ?? []).map(({ id, name }) => ({ value: id, label: name }))]} />;
}

/** The chosen leads to one open stage (crm.manage), all or nothing. Won and lost have their own steps on the lead. */
export function MoveLeads({ leads, stages, onDone }: { leads: Prospect[]; stages: Stage[] | undefined; onDone: () => void }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [move, state] = useBulkMoveMutation();
  const closed = leads.some((lead) => stages?.find((stage) => stage.slug === lead.stage)?.kind !== "open");
  async function save(stage: string) {
    const result = await move({ stage, items: itemsOf(leads) });
    if (result.error) return false;
    toast.success(fill("Moved: {n}", { n: result.data.moved }));
    onDone();
    return true;
  }
  return <BulkDialog icon={<ColumnsIcon />} button={tx("Change stage")} title={fill("Change the stage of the chosen leads ({n})", { n: leads.length })} text={tx("Winning or losing a lead is done on its own page. If one lead cannot move, none does.")}
    label={tx("Stage")} hint={tx("Choose a stage")} busy={state.isLoading} error={state.error} onSave={save} disabled={closed} why={closed ? tx("A converted lead is chosen: its stage is final.") : undefined}
    choices={(stages ?? []).filter((stage) => stage.kind === "open" && stage.is_active).map(({ slug, name }) => ({ value: slug, label: tx(name) }))} />;
}
