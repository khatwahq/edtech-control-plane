import {
  type Active, type Announcements, type CollisionDetection, DndContext, type DragEndEvent, DragOverlay,
  type DragStartEvent, KeyboardSensor, type KeyboardCoordinateGetter, type Over, PointerSensor, pointerWithin,
  rectIntersection, useDraggable, useDroppable, useSensor, useSensors,
} from "@dnd-kit/core";
import { ChevronDown, ChevronRight, GripVertical, LayoutGrid, Table2, UserRound } from "lucide-react";
import { useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api/api";
import { edgeAttributes, useScrollEdges } from "@/lib/useScrollEdges";
import { cn } from "@/lib/utils";

import { crmErrorText, isStale } from "./codes";
import {
  type Counts, type Prospect, type ProspectFilters, type Stage, type StageColor, useChangeStageMutation,
  useGetProspectsQuery,
} from "./crmApi";
import { FollowUpStatusPill, TonePill } from "./look";
import { LostDialog } from "./PipelineDialogs";

/**
 * The table/board toggle of the Deal CRM's `pages/deals/Deals.tsx` (its `kanban-actions.tsx`), kept in the URL
 * (`view=board`), never in browser storage.
 */
export function ViewToggle({ board, onChange }: { board: boolean; onChange: (board: boolean) => void }) {
  return (
    <div role="group" aria-label="View" className="flex items-center gap-1 border border-ui-line rounded-lg p-1 bg-ui-card">
      <Button variant={board ? "ghost" : "default"} size="icon" className="h-8 w-8" aria-label="Table" aria-pressed={!board}
        onClick={() => onChange(false)}>
        <Table2 className="h-4 w-4" aria-hidden="true" />
      </Button>
      <Button variant={board ? "default" : "ghost"} size="icon" className="h-8 w-8" aria-label="Board" aria-pressed={board}
        onClick={() => onChange(true)}>
        <LayoutGrid className="h-4 w-4" aria-hidden="true" />
      </Button>
    </div>
  );
}

/** The Deal CRM's card edge (deal-card.tsx STATUS_COLORS), in the stage's tone. */
const TONE_EDGE: Record<StageColor, string> = {
  neutral: "border-l-ui-line-strong",
  info: "border-l-ui-primary",
  primary: "border-l-ui-primary",
  warning: "border-l-ui-warn",
  success: "border-l-ui-good",
  danger: "border-l-ui-bad",
};

/** A card moved on screen ahead of the server: shown in `to`, hidden from `from`, until the server agrees or refuses. */
interface Move {
  prospect: Prospect;
  from: string;
  to: string;
}

const prospectOf = (active: Active | null) => active?.data.current?.prospect as Prospect | undefined;
const stageOf = (over: Over | null) => over?.data.current?.stage as Stage | undefined;

/** Pointer first (the column under the pointer); the keyboard has no pointer, so the card's own rectangle decides. */
const collision: CollisionDetection = (args) => {
  const hits = pointerWithin(args);
  return hits.length ? hits : rectIntersection(args);
};

/**
 * The keyboard's move: Left and Right jump to the previous or next column that takes a drop (Converted never does),
 * so a stage is reached in one key press per column. Up and Down do nothing: a column's order is the server's sort.
 */
const columnKeys: KeyboardCoordinateGetter = (event, { context: { collisionRect, droppableRects, droppableContainers } }) => {
  if (event.code !== "ArrowRight" && event.code !== "ArrowLeft") return undefined;
  event.preventDefault();
  if (!collisionRect) return undefined;
  const columns = droppableContainers.getEnabled()
    .map((container) => droppableRects.get(container.id))
    .filter((rect) => rect !== undefined)
    .sort((one, two) => one.left - two.left);
  const middle = collisionRect.left + collisionRect.width / 2;
  const target = event.code === "ArrowRight"
    ? columns.find((rect) => rect.left > middle)
    : columns.filter((rect) => rect.left + rect.width < middle).at(-1);
  if (!target) return undefined;
  return { x: target.left + Math.max(0, (target.width - collisionRect.width) / 2), y: target.top + 8 };
};

const announcements: Announcements = {
  onDragStart: ({ active }) => `Picked up ${prospectOf(active)?.name ?? "the lead"}. Left and Right choose a stage, Space drops it there, Escape cancels.`,
  onDragOver: ({ active, over }) => {
    const prospect = prospectOf(active);
    const name = prospect?.name ?? "The lead";
    const stage = stageOf(over);
    if (!stage) return `${name} is not over a stage.`;
    // the first "over" comes with the pick-up and would replace its words: say both
    if (stage.slug === prospect?.stage) return `Picked up ${name}, in ${stage.name}. Left and Right choose a stage, Space drops it there, Escape cancels.`;
    return `${name} is over ${stage.name}.`;
  },
  onDragEnd: ({ active, over }) => {
    const prospect = prospectOf(active);
    const stage = stageOf(over);
    const name = prospect?.name ?? "The lead";
    if (!stage || stage.slug === prospect?.stage) return `${name} was not moved.`;
    if (stage.kind === "lost") return `${name} was dropped on ${stage.name}: choose the lost reason.`;
    return `${name} was dropped on ${stage.name}.`;
  },
  onDragCancel: ({ active }) => `Moving ${prospectOf(active)?.name ?? "the lead"} was cancelled. It stays where it was.`,
};

const screenReaderInstructions = {
  draggable: "To move this lead to another stage, press Space, then Left or Right to choose the stage, and Space again to drop it there. Escape cancels.",
};

/**
 * Prospects as a board (`/crm?view=board`; docs/design/crm.md §6), the Deal CRM's `components/deals/kanban/`: one
 * column per active open stage (a deactivated one only while it still holds prospects), then Lost and Converted,
 * collapsed and read-only. Each column loads its own stage, 50 cards at a time ("Show more"); its header counts come
 * from the scoped counts API. A card shows the name, brand, assignee and next follow-up status: no phone or email.
 *
 * Dragging (crm.manage, on a prospect the caller may manage) moves the stage through the stage API with the card's
 * version; a refusal puts the card back and says why. A drop on Lost opens the lost-reason dialog, and Cancel puts the
 * card back. Converted is never a drop target, and a lost or converted card is not draggable. The keyboard moves a
 * card too (Space, Left or Right, Space), with every step announced.
 */
export function ProspectsBoard({ stages, filters, counts, found, canDrag, empty }: {
  stages: Stage[];
  /** The list's search and drawer filters (never a stage: the columns are the stages) and its sort. */
  filters: ProspectFilters;
  counts: Counts | undefined;
  /** A phone or email lookup's answer: the board shows only these, in their columns. */
  found: Prospect[] | null;
  canDrag: (prospect: Prospect) => boolean;
  /** Shown instead of the columns when there is no prospect at all. */
  empty?: React.ReactNode;
}) {
  const dispatch = useAppDispatch();
  const [moves, setMoves] = useState<Record<string, Move>>({});
  const [dragged, setDragged] = useState<Prospect | null>(null);
  const [losing, setLosing] = useState<Prospect | null>(null);
  const lostSaved = useRef(false);
  const [changeStage] = useChangeStageMutation();
  const [followEdges, edges] = useScrollEdges<HTMLDivElement>();
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 8 } }),
    useSensor(KeyboardSensor, { coordinateGetter: columnKeys }),
  );

  const ordered = [...stages].sort((one, two) => one.order - two.order || one.slug.localeCompare(two.slug));
  const open = ordered.filter((stage) => stage.kind === "open" && (stage.is_active || (counts?.stages[stage.slug] ?? 0) > 0));
  const closed = [...ordered.filter((stage) => stage.kind === "lost"), ...ordered.filter((stage) => stage.kind === "won")];

  function forget(id: string) {
    setMoves((current) => Object.fromEntries(Object.entries(current).filter(([key]) => key !== id)));
  }
  function place(prospect: Prospect, to: string) {
    setMoves((current) => ({ ...current, [prospect.id]: { prospect: { ...prospect, stage: to }, from: prospect.stage, to } }));
  }
  /** Once the server agreed: wait for the refetched columns and counts, then let them show the card. */
  async function settle(id: string) {
    await Promise.all(dispatch(api.util.getRunningQueriesThunk()));
    forget(id);
  }

  async function move(prospect: Prospect, target: Stage) {
    place(prospect, target.slug);
    const result = await changeStage({ id: prospect.id, version: prospect.version, stage: target.slug });
    if (result.error) {
      forget(prospect.id);
      const fields = (result.error as { fields?: Record<string, string[]> }).fields;
      toast.error(fields?.stage?.join(" ") ?? crmErrorText(result.error));
      // someone changed it meanwhile: show it as it is now, so the next move names the current version
      if (isStale(result.error)) dispatch(api.util.invalidateTags(["Prospects"]));
      return;
    }
    toast.success(`${prospect.name} moved to ${target.name}.`);
    await settle(prospect.id);
  }

  function onDragStart({ active }: DragStartEvent) {
    setDragged(prospectOf(active) ?? null);
  }
  function onDragEnd({ active, over }: DragEndEvent) {
    setDragged(null);
    const prospect = prospectOf(active);
    const target = stageOf(over);
    if (!prospect || !target || target.slug === prospect.stage || !canDrag(prospect)) return;
    if (target.kind === "lost") {
      place(prospect, target.slug);
      lostSaved.current = false;
      setLosing(prospect);
      return;
    }
    if (target.kind !== "open" || !target.is_active) return; // Converted only by the conversion (C6)
    void move(prospect, target);
  }

  if (empty && counts && Object.values(counts.stages).every((count) => count === 0)) return <>{empty}</>;

  return (
    <>
      <DndContext sensors={sensors} collisionDetection={collision} onDragStart={onDragStart} onDragEnd={onDragEnd}
        onDragCancel={() => setDragged(null)} accessibility={{ announcements, screenReaderInstructions }}>
        {/* nine columns are wider than the window: the strip scrolls, with the list's drawn scrollbar and edge fades */}
        <div className="scroll-x-frame" {...edgeAttributes(edges)}>
        <div ref={followEdges} className="scroll-x-visible flex gap-4 overflow-x-auto pb-4">
          {open.map((stage) => (
            <Column key={stage.slug} stage={stage} filters={filters} counts={counts} found={found} moves={moves}
              canDrag={canDrag} dropTarget={stage.is_active} />
          ))}
          {closed.map((stage) => (
            <Column key={stage.slug} stage={stage} filters={filters} counts={counts} found={found} moves={moves}
              canDrag={() => false} dropTarget={stage.kind === "lost"} collapsible dragging={dragged !== null} />
          ))}
        </div>
        </div>
        <DragOverlay>
          {dragged ? <CardBody prospect={dragged} edge={TONE_EDGE[stages.find((stage) => stage.slug === dragged.stage)?.color ?? "neutral"]} lifted /> : null}
        </DragOverlay>
      </DndContext>
      {losing && (
        <LostDialog prospect={losing} open
          onLost={() => { lostSaved.current = true; }}
          onOpenChange={(next) => {
            if (next) return;
            const id = losing.id;
            setLosing(null);
            if (lostSaved.current) void settle(id);
            else forget(id); // Cancel: the card goes back
          }} />
      )}
    </>
  );
}

function Column({ stage, filters, counts, found, moves, canDrag, dropTarget, collapsible = false, dragging = false }: {
  stage: Stage;
  filters: ProspectFilters;
  counts: Counts | undefined;
  found: Prospect[] | null;
  moves: Record<string, Move>;
  canDrag: (prospect: Prospect) => boolean;
  dropTarget: boolean;
  collapsible?: boolean;
  dragging?: boolean;
}) {
  const { setNodeRef, isOver } = useDroppable({ id: stage.slug, data: { stage }, disabled: !dropTarget });
  const [shown, setShown] = useState(!collapsible);
  const [pages, setPages] = useState(1);
  const last = useGetProspectsQuery({ ...filters, stage: stage.slug, page: pages }, { skip: !shown || found !== null });
  const arrivals = Object.values(moves).filter((item) => item.to === stage.slug);
  const departures = Object.values(moves).filter((item) => item.from === stage.slug).length;
  const rows = found?.filter((prospect) => prospect.stage === stage.slug && !moves[prospect.id]);
  const base = found !== null ? rows?.length : counts?.stages[stage.slug];
  const count = base === undefined ? undefined : base + arrivals.length - departures;
  const draggable = (prospect: Prospect) => stage.kind === "open" && canDrag(prospect);
  const edge = TONE_EDGE[stage.color] ?? TONE_EDGE.neutral;
  const listId = `board-column-${stage.slug}`;

  return (
    <section ref={setNodeRef} aria-label={stage.name} data-board-column={stage.slug}
      className={cn(
        "rounded-2xl border border-ui-line bg-ui-card shadow-sm self-start shrink-0 transition-colors",
        collapsible && !shown ? "w-56" : "w-72",
        isOver && "ring-2 ring-primary/40 bg-primary/5",
        dragging && !dropTarget && "opacity-60",
      )}>
      <header className="flex items-center justify-between gap-2 px-3 py-3">
        <div className="flex items-center gap-2 min-w-0">
          <TonePill tone={stage.color}>{stage.name}</TonePill>
          {count === undefined ? <Skeleton className="h-4 w-5" /> : <span className="text-sm font-medium text-ui-ink-soft" aria-label={`${count} ${count === 1 ? "lead" : "leads"}`}>{count}</span>}
        </div>
        {collapsible && (
          <Button variant="ghost" size="sm" className="h-7 px-2 text-xs text-ui-ink-soft" aria-expanded={shown} aria-controls={listId}
            aria-label={`${shown ? "Hide" : "Show"} ${stage.name}`} onClick={() => setShown(!shown)}>
            {shown ? <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" /> : <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />}
            {shown ? "Hide" : "Show"}
          </Button>
        )}
      </header>
      {collapsible && (
        <p className="px-3 -mt-1 pb-2 text-xs text-ui-ink-muted">
          {stage.kind === "lost" ? "Read-only. Drop a card here to mark it lost." : "Read-only. Only a conversion moves a lead here."}
        </p>
      )}
      {shown && (
        <div id={listId} role="list" aria-label={`${stage.name} leads`} className="space-y-2.5 px-3 pb-3 min-h-[80px]">
          {arrivals.map((item) => (
            <ProspectCard key={item.prospect.id} prospect={item.prospect} edge={edge} draggable={draggable(item.prospect)} />
          ))}
          {found !== null
            ? rows?.map((prospect) => <ProspectCard key={prospect.id} prospect={prospect} edge={edge} draggable={draggable(prospect)} />)
            : Array.from({ length: pages }, (_, index) => (
              <ColumnPage key={index + 1} stage={stage.slug} page={index + 1} filters={filters} moves={moves} edge={edge} draggable={draggable} />
            ))}
          {count === 0 && <p className="py-4 text-center text-xs text-ui-ink-muted">No leads</p>}
          {found === null && last.currentData?.next && (
            <Button variant="ghost" className="w-full h-9 text-sm text-ui-ink-soft hover:bg-ui-sunken font-normal" disabled={last.isFetching}
              aria-label={`Show more in ${stage.name}`} onClick={() => setPages(pages + 1)}>
              Show more
            </Button>
          )}
        </div>
      )}
    </section>
  );
}

/** One page (50 cards) of a column; a card moved on screen is drawn by its target column instead. */
function ColumnPage({ stage, page, filters, moves, edge, draggable }: {
  stage: string;
  page: number;
  filters: ProspectFilters;
  moves: Record<string, Move>;
  edge: string;
  draggable: (prospect: Prospect) => boolean;
}) {
  const { currentData, isError, error } = useGetProspectsQuery({ ...filters, stage, page });
  if (isError) return <p role="alert" className="py-2 text-xs text-ui-bad">{crmErrorText(error)}</p>;
  if (!currentData) return <><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /></>;
  return (
    <>
      {currentData.results.filter((prospect) => !moves[prospect.id]).map((prospect) => (
        <ProspectCard key={prospect.id} prospect={prospect} edge={edge} draggable={draggable(prospect)} />
      ))}
    </>
  );
}

/** The Deal CRM's `deal-card.tsx`: dragged from anywhere on it; the grip is the keyboard's handle. */
function ProspectCard({ prospect, edge, draggable }: { prospect: Prospect; edge: string; draggable: boolean }) {
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, isDragging } = useDraggable({
    id: prospect.id, data: { prospect }, disabled: !draggable,
  });
  return (
    <div ref={setNodeRef} role="listitem" data-board-card={prospect.id} {...(draggable ? listeners : {})} className={cn(isDragging && "opacity-50")}>
      <CardBody prospect={prospect} edge={edge} draggable={draggable}
        handle={draggable && (
          <Button variant="ghost" size="icon" ref={setActivatorNodeRef} {...attributes} aria-roledescription="draggable lead"
            aria-label={`Move ${prospect.name}`} className="-m-1 h-6 w-6 shrink-0 text-ui-ink-muted hover:text-ui-ink-soft cursor-grab">
            <GripVertical className="h-4 w-4" aria-hidden="true" />
          </Button>
        )} />
    </div>
  );
}

function CardBody({ prospect, edge, draggable = false, lifted = false, handle }: {
  prospect: Prospect;
  edge: string;
  draggable?: boolean;
  lifted?: boolean;
  handle?: React.ReactNode;
}) {
  const next = prospect.next_follow_up;
  return (
    <Card data-board-overlay={lifted ? prospect.id : undefined} className={cn(
      "border-l-4 shadow-sm transition-all duration-200", edge,
      draggable && "cursor-move hover:shadow-md hover:-translate-y-0.5",
      lifted && "shadow-lg rotate-1 cursor-grabbing",
    )}>
      <CardContent className="p-3">
        <div className="space-y-2.5">
          <div className="flex items-start justify-between gap-2">
            <Link to={`/crm/leads/${prospect.id}`} className="font-semibold text-sm text-ui-ink hover:text-primary break-words min-w-0">
              {prospect.name}
            </Link>
            {handle}
          </div>
          {prospect.brand_name && <p className="text-xs text-ui-ink-soft break-words">{prospect.brand_name}</p>}
          <div className="flex items-center justify-between gap-2 pt-2 mt-2 border-t border-ui-line">
            <span className="inline-flex items-center gap-1 text-xs text-ui-ink-soft min-w-0">
              <UserRound className="h-3.5 w-3.5 shrink-0 text-ui-ink-muted" aria-hidden="true" />
              <span className="truncate">{prospect.assignee_name ?? "Unassigned"}</span>
            </span>
            {next ? <FollowUpStatusPill status={next.status} /> : <span className="text-xs text-ui-ink-muted whitespace-nowrap">No next step</span>}
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
