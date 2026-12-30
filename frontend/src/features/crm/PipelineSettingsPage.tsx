import {
  closestCenter, DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, useSensor, useSensors,
} from "@dnd-kit/core";
import {
  arrayMove, SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical, List } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";

import { SettingsFrame } from "@/components/crm/SettingsFrame";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge } from "@/components/ui/status-badge";
import { TabsContent } from "@/components/ui/tabs";
import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { EmptyBlock, LoadingLine } from "@/features/finance/expenses/states";
import { PlusMark } from "@/features/finance/page/parts";
import { EditButton, ItemList, ItemRow, ListPart, OfferSwitch } from "@/features/settings/ItemRows";
import { HINT } from "@/features/settings/parts";
import type { ApiError } from "@/lib/api/errors";
import { fieldErrors } from "@/lib/api/errorMessages";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { isStale, pipelineErrorText } from "./codes";
import {
  type LostReason, type PipelineChanges, type PipelineList, type Source, type Stage, type StageColor,
  useAddPipelineRowMutation, useEditPipelineRowMutation, useGetCrmOptionsQuery, useReorderPipelineMutation,
} from "./crmApi";
import { TonePill } from "./look";

/**
 * The Pipeline settings (docs/design/crm.md §6), in Settings: the stages, the lost reasons and the sources, each a list
 * in its tab (`?tab=`). Holders of pipeline.configure add, rename, recolour, reorder (drag), switch off and on again; the
 * server checks every write again. Other CRM readers see the same lists. Nothing is deleted: a row that is off keeps its
 * leads and is no longer offered. Converted and Lost are system stages: renamed and recoloured only, always last.
 */

type Row = Stage | LostReason | Source;
type Tab = { list: PipelineList; label: string; text: string; none: string; add: string; addTitle: string; offText: string };

const TABS: Tab[] = [
  {
    list: "stages", label: "Stages", none: "No stages yet", add: "Add stage", addTitle: "Add a stage",
    text: "The steps a lead moves through, in this order. Converted and Lost always come last.",
    offText: "It is no longer offered. Leads already in it stay there until someone moves them. Nothing is deleted.",
  },
  {
    list: "lost-reasons", label: "Lost reasons", none: "No lost reasons yet", add: "Add lost reason", addTitle: "Add a lost reason",
    text: "Why a lead was lost. A reason can ask for a few written words.",
    offText: "It is no longer offered. Leads that already have it keep it. Nothing is deleted.",
  },
  {
    list: "sources", label: "Sources", none: "No sources yet", add: "Add source", addTitle: "Add a source",
    text: "Where a lead came from.",
    offText: "It is no longer offered. Leads that already have it keep it. Nothing is deleted.",
  },
];

/** The stage colours: the panel's badge tones (backend crm/models.py Color), never a free value. */
const STAGE_COLORS: { value: StageColor; label: string }[] = [
  { value: "neutral", label: "Grey" },
  { value: "info", label: "Blue" },
  { value: "primary", label: "Khatwa blue" },
  { value: "warning", label: "Amber" },
  { value: "success", label: "Green" },
  { value: "danger", label: "Red" },
];

const isStage = (row: Row): row is Stage => "kind" in row;
const isReason = (row: Row): row is LostReason => "requires_description" in row;

export function PipelineSettingsPage() {
  const fill = useFilledBoardText();
  const canConfigure = hasPermission(useMe(), "pipeline.configure", "all");
  const [params, setParams] = useSearchParams();
  const tab = TABS.find((candidate) => candidate.list === params.get("tab")) ?? TABS[0]!;
  const options = useGetCrmOptionsQuery();
  const lists: Record<PipelineList, Row[]> | undefined = options.data && {
    stages: options.data.stages, "lost-reasons": options.data.lost_reasons, sources: options.data.sources,
  };

  return (
    <SettingsFrame at="/pipeline" list={tab.list === "lost-reasons" ? "lost_reasons" : tab.list} title={fill("Settings")}>
      <UnderlineTabs value={tab.list} onValueChange={(value) => setParams(value === "stages" ? {} : { tab: value }, { replace: true })}>
        <UnderlineTabsList aria-label={fill("Pipeline")}>
          {TABS.map((item) => <UnderlineTab key={item.list} value={item.list} count={lists?.[item.list].length}>{fill(item.label)}</UnderlineTab>)}
        </UnderlineTabsList>
        <TabsContent value={tab.list} className="mt-6 focus-visible:outline-none">
          {options.isError && !lists ? <QueryError title={fill("Could not load the pipeline")} error={options.error} retry={options.refetch} />
            : !lists ? <LoadingLine>{fill("Loading")}</LoadingLine> : <PipelineListPanel key={tab.list} tab={tab} rows={lists[tab.list]} canConfigure={canConfigure} />}
        </TabsContent>
      </UnderlineTabs>
    </SettingsFrame>
  );
}

function PipelineListPanel({ tab, rows, canConfigure }: { tab: Tab; rows: Row[]; canConfigure: boolean }) {
  const fill = useFilledBoardText();
  const sorted = [...rows].sort((one, two) => one.order - two.order || one.slug.localeCompare(two.slug));
  // the rows a reorder names: every open stage (active or not), or every row of the other lists; the system stages stay
  const movable = sorted.filter((row) => !isStage(row) || row.kind === "open");
  const fixed = sorted.filter((row) => isStage(row) && row.kind !== "open");

  return (
    <ListPart title={fill(tab.label)} text={`${fill(tab.text)}${canConfigure && movable.length > 1 ? ` ${fill("Drag a row by its handle to change the order.")}` : ""}`} action={canConfigure && <RowDialog tab={tab} />}>
      <SortableRows tab={tab} rows={movable} canConfigure={canConfigure} />
      {fixed.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-[13px] font-medium text-t2">{fill("System stages")}</h3>
          <ItemList aria-label={fill("System stages")}>
            {fixed.map((row, index) => <RowCard key={row.id} tab={tab} row={row} place={movable.length + index + 1} canConfigure={canConfigure} />)}
          </ItemList>
          <p className={HINT}>{fill("Always last. They can be renamed and recoloured, never switched off.")}</p>
        </div>
      )}
      {!canConfigure && <p role="note" className={HINT}>{fill("Read only. Changing the pipeline needs the permission to configure it.")}</p>}
    </ListPart>
  );
}

/**
 * The rows in their order, dragged by their handle (dnd-kit sortable, the board's library; the keyboard moves one too:
 * Space, the arrows, Space). A drop sends the full new order with every row's version in one request; until the server
 * answers the list shows the new order. A refusal puts it back and says why; a stale one reloads the list first.
 */
function SortableRows({ tab, rows, canConfigure }: { tab: Tab; rows: Row[]; canConfigure: boolean }) {
  const fill = useFilledBoardText();
  const [reorder, reordering] = useReorderPipelineMutation();
  const [pending, setPending] = useState<string[] | null>(null);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const byId = new Map(rows.map((row) => [row.id, row]));
  const shown = pending && pending.every((rowId) => byId.has(rowId)) && pending.length === rows.length
    ? pending.map((rowId) => byId.get(rowId)!)
    : rows;
  // the lists reloaded (after the server agreed, or refused): show them as they are now
  const key = rows.map((row) => `${row.id}:${row.version}`).join(",");
  useEffect(() => setPending(null), [key]);

  async function onDragEnd({ active, over }: DragEndEvent) {
    if (!over || active.id === over.id || reordering.isLoading) return;
    const ids = shown.map((row) => row.id);
    const next = arrayMove(ids, ids.indexOf(String(active.id)), ids.indexOf(String(over.id)));
    setPending(next);
    const result = await reorder({ list: tab.list, items: next.map((rowId) => ({ id: rowId, version: byId.get(rowId)!.version })) });
    if (result.error) {
      setPending(null);
      toast.error(fill(pipelineErrorText(result.error)));
      return;
    }
    toast.success(fill("Order saved."));
  }

  if (!rows.length) return <EmptyBlock icon={List} title={fill(tab.none)} text={fill("Add the first one to offer it on leads.")} />;
  const list = (
    <ItemList aria-label={fill(tab.label)}>
      {shown.map((row, index) => <RowCard key={row.id} tab={tab} row={row} place={index + 1} canConfigure={canConfigure} sortable={canConfigure} />)}
    </ItemList>
  );
  if (!canConfigure) return list;
  const said = (id: unknown) => fill(byId.get(String(id))?.name ?? "");
  const placeOf = (id: unknown) => shown.findIndex((row) => row.id === id) + 1;
  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={(event) => void onDragEnd(event)}
      accessibility={{
        screenReaderInstructions: { draggable: fill("Press Space to pick the row up, the arrows to move it, Space again to put it down, and Escape to leave it where it was.") },
        announcements: {
          onDragStart: ({ active }) => fill("Picked up {name}.", { name: said(active.id) }),
          onDragOver: ({ active, over }) => (over ? fill("{name} is at place {place}.", { name: said(active.id), place: placeOf(over.id) }) : undefined),
          onDragEnd: ({ active, over }) => (over ? fill("{name} was put at place {place}.", { name: said(active.id), place: placeOf(over.id) }) : undefined),
          onDragCancel: ({ active }) => fill("{name} was not moved.", { name: said(active.id) }),
        },
      }}>
      <SortableContext items={shown.map((row) => row.id)} strategy={verticalListSortingStrategy}>{list}</SortableContext>
    </DndContext>
  );
}

function RowCard({ tab, row, place, canConfigure, sortable = false }: {
  tab: Tab; row: Row; place: number; canConfigure: boolean; sortable?: boolean;
}) {
  const fill = useFilledBoardText();
  const drag = useSortable({ id: row.id, disabled: !sortable });
  const [edit] = useEditPipelineRowMutation();
  const name = fill(row.name);
  const system = isStage(row) && row.is_system;
  return (
    <ItemRow ref={sortable ? drag.setNodeRef : undefined} data-pipeline-row={row.slug} place={place} name={name} off={!row.is_active}
      style={sortable ? { transform: CSS.Translate.toString(drag.transform), transition: drag.transition } : undefined}
      className={drag.isDragging ? "relative z-10 rounded-lg border-transparent shadow-md ring-1 ring-primary" : undefined}
      handle={sortable && (
        <Button type="button" variant="ghost" size="icon" className="-ms-1.5 size-7 flex-none cursor-grab touch-none text-t3" aria-label={fill("Move {name}", { name })} {...drag.attributes} {...drag.listeners}>
          <GripVertical aria-hidden="true" strokeWidth={1.75} className="size-3.5" />
        </Button>
      )}
      badges={<>
        {isStage(row) && <TonePill tone={row.color}>{fill(STAGE_COLORS.find((item) => item.value === row.color)?.label ?? row.color)}</TonePill>}
        {isReason(row) && row.requires_description && <StatusBadge>{fill("Asks for a few words")}</StatusBadge>}
        {!row.is_active && <StatusBadge>{fill("Off")}</StatusBadge>}
      </>}
      actions={canConfigure && <>
        <RowDialog tab={tab} row={row} />
        {system ? <span className="w-8" /> : <OfferSwitch name={name} active={row.is_active} offText={tab.offText} version={row.version} describe={pipelineErrorText} run={(version, offered) => edit({ list: tab.list, id: row.id, version, is_active: offered })} />}
      </>} />
  );
}

/**
 * Add a row, or edit one (rename, recolour a stage, "needs a description" for a lost reason): the Deal CRM's
 * create/edit modal (StagesSettings). An edit names the version it was opened on; when someone changed the row
 * meanwhile the server refuses (409) and sends it as it is now: the dialog takes that version, keeps what this person
 * typed, and says so; saving again is a decision on the new state.
 */
function RowDialog({ tab, row: opened }: { tab: Tab; row?: Row }) {
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  const [row, setRow] = useState(opened);
  const [name, setName] = useState(opened?.name ?? "");
  const [color, setColor] = useState<StageColor>(opened && isStage(opened) ? opened.color : "neutral");
  const [needsDescription, setNeedsDescription] = useState(opened && isReason(opened) ? opened.requires_description : false);
  const [error, setError] = useState<unknown>(null);
  const [add, adding] = useAddPipelineRowMutation();
  const [edit, editing] = useEditPipelineRowMutation();
  const busy = adding.isLoading || editing.isLoading;
  const colorsId = useId();
  const stage = tab.list === "stages";
  const reason = tab.list === "lost-reasons";

  function reset(next?: Row) {
    setRow(next);
    setName(next?.name ?? "");
    setColor(next && isStage(next) ? next.color : "neutral");
    setNeedsDescription(next && isReason(next) ? next.requires_description : false);
    setError(null);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setError(null);
    const changes: PipelineChanges = {
      ...(name.trim() !== row?.name && { name: name.trim() }),
      ...(stage && (!row || (isStage(row) && color !== row.color)) && { color }),
      ...(reason && (!row || (isReason(row) && needsDescription !== row.requires_description)) && { requires_description: needsDescription }),
    };
    const result = row
      ? await edit({ list: tab.list, id: row.id, version: row.version, ...changes })
      : await add({ list: tab.list, ...changes, name: name.trim() });
    if (result.error) {
      setError(result.error);
      const current = row && isStale(result.error) ? (result.error as ApiError).current as Row | undefined : undefined;
      if (current) {
        // what this person did not touch follows the current row; what they changed stays theirs, to save again
        if (name.trim() === row!.name) setName(current.name);
        if (isStage(current) && isStage(row!) && color === row.color) setColor(current.color);
        if (isReason(current) && isReason(row!) && needsDescription === row.requires_description) setNeedsDescription(current.requires_description);
        setRow(current);
      }
      return;
    }
    setOpen(false);
    toast.success(fill(row ? "{name} saved." : "{name} added.", { name: fill(name.trim()) }));
  }

  const max = stage ? 60 : 80;
  const fields = fieldErrors(error);
  return (
    <Dialog open={open} onOpenChange={(next) => { if (next) reset(opened); setOpen(next); }}>
      <DialogTrigger asChild>
        {opened ? <EditButton name={fill(opened.name)} /> : <Button type="button" size="compact"><PlusMark />{fill(tab.add)}</Button>}
      </DialogTrigger>
      {open && (
        <DialogContent size="form">
          <form onSubmit={(event) => void submit(event)} className="grid gap-4">
            <DialogHeader><DialogTitle>{opened ? fill("Edit {name}", { name: fill(opened.name) }) : fill(tab.addTitle)}</DialogTitle></DialogHeader>
            <DialogDescription>{fill(opened ? "The new name shows everywhere, on the leads that already have it too." : stage ? "A new stage goes after the other open stages. Drag it to another place later." : "A new one goes last. Drag it to another place later.")}</DialogDescription>
            <Field label={fill("Name")} error={fields.name?.map((text) => fill(text)).join(" ")}
              hint={opened && fill(opened.name) !== opened.name ? fill("The panel shows this name in Arabic as: {name}", { name: fill(opened.name) }) : undefined}>
              <Input dir="auto" value={name} maxLength={max} required onChange={(event) => setName(event.target.value)} />
            </Field>
            {stage && (
              <fieldset className="m-0 flex min-w-0 flex-col gap-2 border-0 p-0" aria-describedby={colorsId}>
                <legend className="mb-2 p-0 text-[12.5px] font-medium text-t1">{fill("Colour · section")}</legend>
                <div className="flex flex-wrap gap-2">
                  {STAGE_COLORS.map((item) => (
                    <label key={item.value} className={cn(
                      "cursor-pointer rounded-full ring-offset-2 ring-offset-surface has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring",
                      color === item.value && "ring-2 ring-primary",
                    )}>
                      <input type="radio" name="color" value={item.value} checked={color === item.value}
                        onChange={() => setColor(item.value)} className="sr-only" />
                      <TonePill tone={item.value}>{fill(item.label)}</TonePill>
                    </label>
                  ))}
                </div>
                <p id={colorsId} className={HINT}>{fill("The colour of its badge on the leads list, the board and the lead's page.")}</p>
              </fieldset>
            )}
            {reason && (
              <div className="flex items-center gap-2">
                <Checkbox id={`${colorsId}-describe`} checked={needsDescription} onCheckedChange={(value) => setNeedsDescription(value === true)} />
                <Label htmlFor={`${colorsId}-describe`}>{fill("Ask for a few words when a lead is lost for this reason")}</Label>
              </div>
            )}
            <FormError message={fields.color?.map((text) => fill(text)).join(" ") ?? (error && !fields.name ? fill(pipelineErrorText(error)) : null)} />
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => setOpen(false)}>{fill("Cancel")}</Button>
              <Button type="submit" loading={busy} disabled={!name.trim()}>{fill(opened ? "Save" : "Add")}</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}
