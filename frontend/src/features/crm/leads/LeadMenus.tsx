import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DatePicker } from "@/components/ui/date-picker";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { LabeledSelect } from "@/components/ui/select-field";
import { ColumnsIcon, FilterIcon } from "@/features/fleet/ClientsBoard";
import { useT } from "@/i18n";
import { formatDayIn } from "@/lib/datetime";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { CrmOptions } from "../crmApi";
import { ALL_LEAD_COLUMNS, LEAD_COLUMNS, type LeadColumn } from "./leadColumns";
import { MENU_FILTERS, type MenuFilter, type MenuValues, activeMenu } from "./leadViews";

const PANEL = "flex max-h-[min(560px,var(--radix-popover-content-available-height))] w-[320px] max-w-[calc(100vw-32px)] flex-col gap-3 overflow-y-auto rounded-xl border border-line-panel bg-popover p-3.5 text-t1 shadow-float";

function Head({ title, note }: { title: string; note: string }) {
  return <div className="flex items-center gap-2"><span className="text-[14px] font-semibold text-t1">{title}</span><span className="ms-auto text-[12px] text-t3">{note}</span></div>;
}

function Range({ label, from, to, onFrom, onTo }: { label: string; from: string; to: string; onFrom: (day: string) => void; onTo: (day: string) => void }) {
  const tx = useBoardText();
  const { language } = useT();
  const day = (value: string, change: (day: string) => void, name: string) => (
    <DatePicker value={value} onChange={change} placeholder={tx(name)} aria-label={`${label}: ${tx(name)}`} display={(chosen) => formatDayIn(chosen, language)} className="w-full min-w-0" />
  );
  return <div role="group" aria-label={label} className="flex flex-col gap-1.5"><span className="text-[12.5px] font-medium text-t2">{label}</span><div className="grid grid-cols-2 gap-2">{day(from, onFrom, "From")}{day(to, onTo, "To")}</div></div>;
}

/** The rest of the filters, applied together; the ones already in the address are its draft. */
export function LeadFilterMenu({ values, options, onApply, board }: {
  values: MenuValues; options: CrmOptions | undefined; onApply: (next: MenuValues) => void;
  /** On the board the stages are the columns, lost and converted among them, and it does not narrow by priority. */
  board?: boolean;
}) {
  const tx = useBoardText();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(values);
  const active = activeMenu(values);
  const set = (name: MenuFilter) => (value: string) => setDraft((current) => ({ ...current, [name]: value }));
  const select = (name: MenuFilter, label: string, any: string, choices: [string, string][]) => (
    <LabeledSelect label={tx(label)} value={draft[name]} onValueChange={set(name)} options={[{ value: "", label: tx(any) }, ...choices.map(([value, text]) => ({ value, label: tx(text) }))]} />
  );
  /** The active rows of a pipeline list, and the one already chosen even if it was switched off since. */
  const offered = (rows: { slug: string; name: string; is_active: boolean }[] | undefined, chosen: string) => (rows ?? []).filter((row) => row.is_active || row.slug === chosen).map((row): [string, string] => [row.slug, row.name]);
  const steps: [string, string][] = [["today", "Follow up today"], ["overdue", "Overdue"], ["due", "Due now"], ["upcoming", "Upcoming"], ["none", "No next step"]];
  return (
    <Popover open={open} onOpenChange={(next) => { if (next) setDraft(values); setOpen(next); }}>
      <PopoverTrigger asChild>
        <Button type="button" variant="secondary" aria-label={active ? `${tx("Filter")}, ${active} ${tx("active · rule")}` : undefined}>
          <FilterIcon />{tx("Filter")}{active > 0 && <span aria-hidden="true" className="font-mono text-[11px] text-primary-text">{active}</span>}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" sideOffset={6} className={PANEL} aria-label={tx("Filter leads")}>
        <Head title={tx("Filter leads")} note={`${activeMenu(draft)} ${tx("active · rule")}`} />
        {select("next", "Next follow-up", "Any", steps)}
        {!board && select("priority", "Priority", "Any", [["high", "High"], ["medium", "Med"], ["low", "Low"]])}
        {select("source", "Source", "Any", offered(options?.sources, draft.source))}
        <Field label={tx("Subject")}><Input value={draft.subject} maxLength={100} onChange={(event) => set("subject")(event.target.value)} /></Field>
        {!board && select("include_closed", "Lost and converted", "Not included", [["true", "Included"]])}
        {select("lost_reason", "Lost reason", "Any", offered(options?.lost_reasons, draft.lost_reason))}
        <Range label={tx("Came in")} from={draft.created_from} to={draft.created_to} onFrom={set("created_from")} onTo={set("created_to")} />
        <Range label={tx("Last action")} from={draft.activity_from} to={draft.activity_to} onFrom={set("activity_from")} onTo={set("activity_to")} />
        <div className="sticky -bottom-3.5 -mx-3.5 -mb-3.5 flex items-center gap-2 border-t border-line bg-popover px-3.5 py-3">
          <Button type="button" variant="ghost" size="compact" onClick={() => setDraft(Object.fromEntries(MENU_FILTERS.map((name) => [name, ""])) as MenuValues)}>{tx("Clear all")}</Button>
          <Button type="button" size="compact" className="ms-auto" onClick={() => { onApply(draft); setOpen(false); }}>{tx("Show the leads")}</Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function Row({ checked, disabled, name, onToggle }: { checked: boolean; disabled?: boolean; name: string; onToggle?: () => void }): ReactNode {
  return <label className="flex h-8 items-center gap-2.5 px-1 text-[13.5px] text-t1"><Checkbox checked={checked} disabled={disabled} onCheckedChange={onToggle} aria-label={name} /><span>{name}</span></label>;
}

export function LeadColumnsMenu({ shown, onShown }: { shown: LeadColumn[]; onShown: (next: LeadColumn[]) => void }) {
  const tx = useBoardText();
  return (
    <Popover>
      <PopoverTrigger asChild><Button type="button" variant="secondary"><ColumnsIcon />{tx("Columns")}</Button></PopoverTrigger>
      <PopoverContent align="end" sideOffset={6} className={PANEL} aria-label={tx("Columns")}>
        <Head title={tx("Columns")} note={`${shown.length + 1} ${tx("of · rule")} ${ALL_LEAD_COLUMNS.length + 1} ${tx("shown")}`} />
        <div className="flex flex-col">
          <Row checked disabled name={tx("Lead · section")} />
          {LEAD_COLUMNS.map(({ id, head }) => <Row key={id} checked={shown.includes(id)} name={tx(head)} onToggle={() => onShown(ALL_LEAD_COLUMNS.filter((one) => (one === id ? !shown.includes(id) : shown.includes(one))))} />)}
        </div>
        <div className="border-t border-line pt-3"><Button type="button" variant="ghost" size="compact" onClick={() => onShown(ALL_LEAD_COLUMNS)}>{tx("Reset")}</Button></div>
      </PopoverContent>
    </Popover>
  );
}
