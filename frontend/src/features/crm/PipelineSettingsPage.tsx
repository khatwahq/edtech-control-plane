import {
  closestCenter, DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, useSensor, useSensors,
} from "@dnd-kit/core";
import {
  arrayMove, SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { Edit2, GitBranch, GripVertical, Lock, Plus } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Field, FormError } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { TableSkeleton } from "@/components/ui/TableSkeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import type { ApiError } from "@/lib/api/errors";
import { fieldErrors } from "@/lib/api/errorMessages";
import { cn } from "@/lib/utils";

import { isStale, pipelineErrorText } from "./codes";
import {
  type LostReason, type PipelineChanges, type PipelineList, type Source, type Stage, type StageColor,
  useAddPipelineRowMutation, useEditPipelineRowMutation, useGetCrmOptionsQuery, useReorderPipelineMutation,
} from "./crmApi";
import { TonePill } from "./look";

/**
 * The Pipeline settings (docs/design/crm.md §6 "Pipeline settings", PR C7): the Deal CRM's stage settings
 * (pages/stages/Stages.tsx, whose list is components/settings/StagesSettings.tsx; CancelReasonsSettings.tsx and
 * ChannelsSettings.tsx for the other two) inside the panel's Settings area, with three tabs: Stages, Lost reasons,
 * Sources. The tab is in the URL (`?tab=`), never in browser storage.
 *
 * Holders of pipeline.configure add, rename, recolour, reorder (drag), deactivate and reactivate; the server checks
 * every write again. Other CRM readers see the same lists read-only. Nothing is deleted: a deactivated row keeps its
 * prospects and is no longer offered as a choice. Converted and Lost are system stages: renamed and recoloured only,
 * always last.
 */

type Row = Stage | LostReason | Source;
type Tab = { list: PipelineList; label: string; noun: string; description: string };

const TABS: Tab[] = [
  {
    list: "stages", label: "Stages", noun: "stage",
    description: "The columns of the board and the pills of the list, in this order. Converted and Lost always come last.",
  },
  {
    list: "lost-reasons", label: "Lost reasons", noun: "lost reason",
    description: "What a lead is marked lost with. A reason can ask for a written description.",
  },
  { list: "sources", label: "Sources", noun: "source", description: "Where a lead came from." },
];

/** The stage colours: the panel's badge tones (backend crm/models.py Color), never a free value. */
const STAGE_COLORS: { value: StageColor; label: string }[] = [
  { value: "neutral", label: "Grey" },
  { value: "info", label: "Blue" },
  { value: "primary", label: "Brand" },
  { value: "warning", label: "Amber" },
  { value: "success", label: "Green" },
  { value: "danger", label: "Red" },
];

/** The Deal CRM's numbered square (StagesSettings: the badge's own colours), in the stage's tone. */
const SQUARE: Record<StageColor, string> = {
  neutral: "bg-gray-100 text-gray-700",
  info: "bg-blue-50 text-blue-700",
  primary: "bg-primary/10 text-primary-text",
  warning: "bg-amber-50 text-amber-800",
  success: "bg-green-50 text-green-700",
  danger: "bg-red-50 text-red-700",
};

const isStage = (row: Row): row is Stage => "kind" in row;
const isReason = (row: Row): row is LostReason => "requires_description" in row;

export function PipelineSettingsPage() {
  const me = useMe();
  const canConfigure = hasPermission(me, "pipeline.configure", "all");
  const [params, setParams] = useSearchParams();
  const tab = TABS.find((candidate) => candidate.list === params.get("tab"))?.list ?? "stages";
  const options = useGetCrmOptionsQuery();
  const lists: Record<PipelineList, Row[]> | undefined = options.data && {
    stages: options.data.stages, "lost-reasons": options.data.lost_reasons, sources: options.data.sources,
  };

  return (
    <section className="space-y-6">
      {/* the Deal CRM's section header (StagesSettings): an icon square, the title and what it is for */}
      <div className="flex items-center gap-3">
        <div className="p-2 bg-primary/10 rounded-lg">
          <GitBranch className="w-6 h-6 text-primary-text" aria-hidden="true" />
        </div>
        <div>
          <h1 className="text-2xl font-medium text-gray-800 dark:text-gray-100">Pipeline</h1>
          <p className="text-gray-600 dark:text-gray-300">The stages leads move through, the reasons they are lost for and where they come from.</p>
        </div>
      </div>
      {!canConfigure && (
        <p role="note" className="flex items-center gap-2 rounded-lg border bg-gray-50 px-4 py-3 text-sm text-gray-600">
          <Lock className="h-4 w-4 flex-shrink-0" aria-hidden="true" />
          Read only. Changing the pipeline needs the permission to configure it.
        </p>
      )}
      <Tabs value={tab} onValueChange={(value) => setParams(value === "stages" ? {} : { tab: value }, { replace: true })}>
        <TabsList aria-label="Pipeline lists">
          {TABS.map((item) => <TabsTrigger key={item.list} value={item.list}>{item.label}</TabsTrigger>)}
        </TabsList>
        {TABS.map((item) => (
          <TabsContent key={item.list} value={item.list} className="mt-6">
            {options.isError ? (
              <EmptyState icon={GitBranch} title="Could not load the pipeline" description={pipelineErrorText(options.error)}
                action={<Button type="button" variant="outline" onClick={() => void options.refetch()}>Try again</Button>} />
            ) : !lists ? <TableSkeleton label={`Loading ${item.label.toLowerCase()}`} /> : (
              <PipelineListPanel tab={item} rows={lists[item.list]} canConfigure={canConfigure} />
            )}
          </TabsContent>
        ))}
      </Tabs>
    </section>
  );
}

function PipelineListPanel({ tab, rows, canConfigure }: { tab: Tab; rows: Row[]; canConfigure: boolean }) {
  const sorted = [...rows].sort((one, two) => one.order - two.order || one.slug.localeCompare(two.slug));
  // the rows a reorder names: every open stage (active or not), or every row of the other lists; the system stages stay
  const movable = sorted.filter((row) => !isStage(row) || row.kind === "open");
  const fixed = sorted.filter((row) => isStage(row) && row.kind !== "open");
  const headingId = useId();

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 id={headingId} className="text-lg font-semibold">{tab.label}</h2>
          <p className="text-sm text-gray-500">{tab.description}{canConfigure && movable.length > 1 ? " Drag a row by its handle to change the order." : ""}</p>
        </div>
        {canConfigure && <RowDialog tab={tab} />}
      </div>
      <SortableRows tab={tab} rows={movable} canConfigure={canConfigure} labelledBy={headingId} />
      {fixed.length > 0 && (
        <div className="space-y-4">
          <h3 className="text-sm font-medium text-gray-500">System stages (always last)</h3>
          <ul aria-label="System stages" className="space-y-4">
            {fixed.map((row, index) => <RowCard key={row.id} tab={tab} row={row} place={movable.length + index + 1} canConfigure={canConfigure} />)}
          </ul>
        </div>
      )}
    </div>
  );
}

/**
 * The rows in their order, dragged by their handle (dnd-kit sortable, the board's library; the keyboard moves one too:
 * Space, the arrows, Space). A drop sends the full new order with every row's version in one request; until the server
 * answers the list shows the new order. A refusal puts it back and says why; a stale one reloads the list first.
 */
function SortableRows({ tab, rows, canConfigure, labelledBy }: { tab: Tab; rows: Row[]; canConfigure: boolean; labelledBy: string }) {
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
      toast.error(pipelineErrorText(result.error));
      return;
    }
    toast.success(`${tab.label} reordered.`);
  }

  if (!rows.length) return <p className="py-8 text-center text-gray-500">No {tab.noun}s yet.</p>;
  const list = (
    <ul aria-labelledby={labelledBy} className="space-y-4">
      {shown.map((row, index) => <RowCard key={row.id} tab={tab} row={row} place={index + 1} canConfigure={canConfigure} sortable={canConfigure} />)}
    </ul>
  );
  if (!canConfigure) return list;
  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={(event) => void onDragEnd(event)}>
      <SortableContext items={shown.map((row) => row.id)} strategy={verticalListSortingStrategy}>{list}</SortableContext>
    </DndContext>
  );
}

/** One row as the Deal CRM's StagesSettings card: its place in a square of its colour, the name, the slug and its flags. */
function RowCard({ tab, row, place, canConfigure, sortable = false }: {
  tab: Tab; row: Row; place: number; canConfigure: boolean; sortable?: boolean;
}) {
  const drag = useSortable({ id: row.id, disabled: !sortable });
  const [edit] = useEditPipelineRowMutation();
  const style = sortable ? { transform: CSS.Transform.toString(drag.transform), transition: drag.transition } : undefined;
  const color: StageColor = isStage(row) ? row.color : "neutral";
  const system = isStage(row) && row.is_system;
  return (
    <li ref={sortable ? drag.setNodeRef : undefined} style={style} data-pipeline-row={row.slug}
      className={cn(
        "bg-white dark:bg-gray-800 rounded-2xl shadow-sm p-4 sm:p-5 border border-gray-100 dark:border-gray-700 hover:shadow-md transition-all duration-300",
        drag.isDragging && "relative z-10 shadow-lg ring-2 ring-primary/30",
        !row.is_active && "bg-gray-50/80",
      )}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 sm:gap-4 flex-1 min-w-0">
          {sortable && (
            <Button type="button" variant="ghost" size="icon" className="h-8 w-8 flex-shrink-0 cursor-grab touch-none text-gray-400"
              aria-label={`Move ${row.name}`} {...drag.attributes} {...drag.listeners}>
              <GripVertical className="h-4 w-4" aria-hidden="true" />
            </Button>
          )}
          <div className={cn("w-10 h-10 sm:w-12 sm:h-12 rounded-lg flex items-center justify-center flex-shrink-0", SQUARE[color])} aria-hidden="true">
            <span className="font-bold text-lg">{place}</span>
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className={cn("text-base sm:text-lg font-semibold text-gray-800 dark:text-gray-200 break-words", !row.is_active && "text-gray-500")}>{row.name}</h3>
              <span className="text-xs px-2 py-1 rounded-full bg-gray-100 dark:bg-gray-700 text-gray-600 dark:text-gray-400 font-mono">{row.slug}</span>
            </div>
            <div className="flex flex-wrap items-center gap-2 mt-2">
              {row.is_active
                ? <span className="text-xs px-2 py-1 rounded-full bg-green-100 dark:bg-green-900/30 text-green-600 dark:text-green-400">Active</span>
                : <span className="text-xs px-2 py-1 rounded-full bg-gray-200 dark:bg-gray-700 text-gray-600 dark:text-gray-300">Inactive</span>}
              {system && (
                <span className="inline-flex items-center gap-1 text-xs px-2 py-1 rounded-full bg-blue-100 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400">
                  <Lock className="h-3 w-3" aria-hidden="true" />System
                </span>
              )}
              {isStage(row) && <TonePill tone={row.color}>{STAGE_COLORS.find((item) => item.value === row.color)?.label ?? row.color}</TonePill>}
              {isReason(row) && row.requires_description && (
                <span className="text-xs px-2 py-1 rounded-full bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400">Needs a description</span>
              )}
            </div>
          </div>
        </div>
        {canConfigure && (
          <div className="flex items-center gap-2">
            <RowDialog tab={tab} row={row} />
            {system ? (
              <span className="text-xs text-gray-500">Never deactivated</span>
            ) : (
              <ConfirmAction
                trigger={row.is_active ? "Deactivate" : "Reactivate"}
                title={`${row.is_active ? "Deactivate" : "Reactivate"} ${row.name}?`}
                description={row.is_active ? deactivateText(tab) : <p>It is offered as a choice again.</p>}
                confirmLabel={row.is_active ? "Deactivate" : "Reactivate"}
                success={row.is_active ? `${row.name} deactivated.` : `${row.name} reactivated.`}
                danger={row.is_active}
                version={row.version}
                describe={pipelineErrorText}
                run={(version) => edit({ list: tab.list, id: row.id, version, is_active: !row.is_active })}
              />
            )}
          </div>
        )}
      </div>
    </li>
  );
}

function deactivateText(tab: Tab) {
  if (tab.list === "stages") {
    return (
      <>
        <p>It is no longer offered: leads cannot be moved into it.</p>
        <p>Leads already in it stay there, and the board keeps showing them under it until they are moved. Nothing is deleted.</p>
      </>
    );
  }
  return (
    <>
      <p>It is no longer offered as a {tab.noun}.</p>
      <p>Leads that already have it keep it and still show it. Nothing is deleted.</p>
    </>
  );
}

/**
 * Add a row, or edit one (rename, recolour a stage, "needs a description" for a lost reason): the Deal CRM's
 * create/edit modal (StagesSettings). An edit names the version it was opened on; when someone changed the row
 * meanwhile the server refuses (409) and sends it as it is now: the dialog takes that version, keeps what this person
 * typed, and says so; saving again is a decision on the new state.
 */
function RowDialog({ tab, row: opened }: { tab: Tab; row?: Row }) {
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
    toast.success(row ? `${name.trim()} saved.` : `${name.trim()} added.`);
  }

  const max = stage ? 60 : 80;
  const fields = fieldErrors(error);
  return (
    <Dialog open={open} onOpenChange={(next) => { if (next) reset(opened); setOpen(next); }}>
      <DialogTrigger asChild>
        {opened ? (
          <Button type="button" variant="outline" size="sm" className="h-8 w-8 p-0" aria-label={`Edit ${opened.name}`}>
            <Edit2 size={14} aria-hidden="true" />
          </Button>
        ) : (
          <Button type="button" className="flex items-center gap-2"><Plus size={18} aria-hidden="true" />Add {tab.noun}</Button>
        )}
      </DialogTrigger>
      {open && (
        <DialogContent className="sm:max-w-[600px]">
          <form onSubmit={(event) => void submit(event)} className="grid gap-4">
            <DialogHeader>
              <DialogTitle>{opened ? `Edit ${opened.name}` : `Add a ${tab.noun}`}</DialogTitle>
            </DialogHeader>
            <DialogDescription>
              {opened
                ? `Its key, ${opened.slug}, stays the same.`
                : `The server gives it a key made from its name; the key never changes.${stage ? " A new stage goes last among the open stages." : ""}`}
            </DialogDescription>
            <Field label="Name">
              <Input value={name} maxLength={max} required onChange={(event) => setName(event.target.value)} />
            </Field>
            {stage && (
              <fieldset className="flex flex-col gap-3" aria-describedby={colorsId}>
                <legend className="text-sm font-medium mb-3">Colour</legend>
                <div className="flex flex-wrap gap-2">
                  {STAGE_COLORS.map((item) => (
                    <label key={item.value} className={cn(
                      "cursor-pointer rounded-full ring-offset-2 has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring",
                      color === item.value && "ring-2 ring-primary",
                    )}>
                      <input type="radio" name="color" value={item.value} checked={color === item.value}
                        onChange={() => setColor(item.value)} className="sr-only" />
                      <TonePill tone={item.value}>{item.label}</TonePill>
                    </label>
                  ))}
                </div>
                <p id={colorsId} className="text-sm text-muted-foreground">The colour of its badge on the list, the board and the lead's page.</p>
              </fieldset>
            )}
            {reason && (
              <div className="flex items-center gap-2">
                <Checkbox id={`${colorsId}-describe`} checked={needsDescription} onCheckedChange={(value) => setNeedsDescription(value === true)} />
                <Label htmlFor={`${colorsId}-describe`}>Needs a description when a lead is marked lost with it</Label>
              </div>
            )}
            <FormError message={fields.name?.join(" ") ?? fields.color?.join(" ") ?? (error ? pipelineErrorText(error) : null)} />
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={busy || !name.trim()}>{opened ? "Save" : "Add"}</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      )}
    </Dialog>
  );
}

