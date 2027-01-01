import {
  type Active, type Announcements, type CollisionDetection, DndContext, type DragEndEvent, DragOverlay,
  type DragStartEvent, KeyboardSensor, type KeyboardCoordinateGetter, type Over, PointerSensor, pointerWithin,
  rectIntersection, useDraggable, useDroppable, useSensor, useSensors,
} from "@dnd-kit/core";
import { ChevronDown, ChevronRight, GripVertical } from "lucide-react";
import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import { api } from "@/lib/api/api";
import { edgeAttributes, useScrollEdges } from "@/lib/useScrollEdges";
import { cn } from "@/lib/utils";
import { type FilledText, useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { crmErrorText, isStale } from "./codes";
import {
  type Counts, type Prospect, type ProspectFilters, type Stage, useChangeStageMutation,
  useGetProspectsQuery,
} from "./crmApi";
import { nextLook, stageLook } from "./leads/leadLook";
import { LostDialog } from "./PipelineDialogs";

/** A card moved on screen ahead of the server: shown in `to`, hidden from `from`, until the server agrees or refuses. */
interface Move {
  prospect: Prospect;
  from: string;
  to: string;
}

const prospectOf = (active: Active | null) => active?.data.current?.prospect as Prospect | undefined;
const stageOf = (over: Over | null) => over?.data.current?.stage as Stage | undefined;

/**
 * The column under the pointer, and no other: over Converted (which takes no drop) a card's edge must not choose its
 * neighbour. The keyboard has no pointer, so there the card's own rectangle decides.
 */
const collision: CollisionDetection = (args) => (args.pointerCoordinates ? pointerWithin(args) : rectIntersection(args));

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

/** What a screen reader hears while a card is moved by the keyboard. */
function spoken(fill: FilledText): { announcements: Announcements; screenReaderInstructions: { draggable: string } } {
  const nameOf = (active: Active) => prospectOf(active)?.name ?? fill("The lead");
  return {
    announcements: {
      onDragStart: ({ active }) => fill("Picked up {name}. Left and Right choose a stage, Space drops it there, Escape cancels.", { name: nameOf(active) }),
      onDragOver: ({ active, over }) => {
        const prospect = prospectOf(active);
        const name = nameOf(active);
        const stage = stageOf(over);
        if (!stage) return fill("{name} is not over a stage.", { name });
        // the first "over" comes with the pick-up and would replace its words: say both
        if (stage.slug === prospect?.stage) return fill("Picked up {name}, in {stage}. Left and Right choose a stage, Space drops it there, Escape cancels.", { name, stage: fill(stage.name) });
        return fill("{name} is over {stage}.", { name, stage: fill(stage.name) });
      },
      onDragEnd: ({ active, over }) => {
        const prospect = prospectOf(active);
        const stage = stageOf(over);
        const name = nameOf(active);
        if (!stage || stage.slug === prospect?.stage) return fill("{name} was not moved.", { name });
        if (stage.kind === "lost") return fill("{name} was dropped on {stage}: choose the lost reason.", { name, stage: fill(stage.name) });
        return fill("{name} was dropped on {stage}.", { name, stage: fill(stage.name) });
      },
      onDragCancel: ({ active }) => fill("Moving {name} was cancelled. It stays where it was.", { name: nameOf(active) }),
    },
    screenReaderInstructions: {
      draggable: fill("To move this lead to another stage, press Space, then Left or Right to choose the stage, and Space again to drop it there. Escape cancels."),
    },
  };
}

/**
 * Prospects as a board (`/crm/leads?view=board`; docs/design/crm.md §6), in the look of the leads list: one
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
  const fill = useFilledBoardText();
  const [moves, setMoves] = useState<Record<string, Move>>({});
  const [dragged, setDragged] = useState<Prospect | null>(null);
  const [losing, setLosing] = useState<Prospect | null>(null);
  const lostSaved = useRef(false);
  const [changeStage] = useChangeStageMutation();
  const [followEdges, edges] = useScrollEdges<HTMLDivElement>();
  // dnd-kit's keyboard scrolling takes a strip to start at 0 and grow, which a right-to-left one does not (Right stops
  // working). So in Arabic the strip itself runs left to right, the columns are placed from the right by `order` (the
  // DOM, and so the reading and Tab order, still begins at the first stage), and it opens at its right end.
  const rtl = useT().language === "ar";
  const strip = useRef<HTMLDivElement | null>(null);
  // one ref for both, and the same one on every render: the edge watcher attaches to it
  const setStrip = useCallback((node: HTMLDivElement | null) => { strip.current = node; followEdges(node); }, [followEdges]);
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
      // the board reloads a stale lead itself, so its sentence does not ask for a reload
      toast.error(fields?.stage?.join(" ") ?? fill(isStale(result.error) ? "Someone else changed this lead meanwhile. It has been reloaded: try again." : crmErrorText(result.error)));
      // someone changed it meanwhile: show it as it is now, so the next move names the current version
      if (isStale(result.error)) dispatch(api.util.invalidateTags(["Prospects"]));
      return;
    }
    toast.success(fill("{name} moved to {stage}.", { name: prospect.name, stage: fill(target.name) }));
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

  const columns = open.length + closed.length;
  useLayoutEffect(() => {
    if (rtl && strip.current) strip.current.scrollLeft = strip.current.scrollWidth;
  }, [rtl, columns]);

  if (empty && counts && Object.values(counts.stages).every((count) => count === 0)) return <>{empty}</>;

  return (
    <>
      <DndContext sensors={sensors} collisionDetection={collision} onDragStart={onDragStart} onDragEnd={onDragEnd}
        onDragCancel={() => setDragged(null)} accessibility={spoken(fill)}>
        {/* nine columns are wider than the window: the strip scrolls, with the list's drawn scrollbar and edge fades */}
        <div className="scroll-x-frame" dir={rtl ? "ltr" : undefined} {...edgeAttributes(edges)}>
        <div ref={setStrip} className="scroll-x-visible flex gap-3 overflow-x-auto pb-4">
          {open.map((stage, index) => (
            <Column key={stage.slug} stage={stage} filters={filters} counts={counts} found={found} moves={moves}
              canDrag={canDrag} dropTarget={stage.is_active} fromRight={rtl ? index : undefined} />
          ))}
          {closed.map((stage, index) => (
            <Column key={stage.slug} stage={stage} filters={filters} counts={counts} found={found} moves={moves}
              canDrag={() => false} dropTarget={stage.kind === "lost"} collapsible dragging={dragged !== null}
              fromRight={rtl ? open.length + index : undefined} />
          ))}
        </div>
        </div>
        <DragOverlay>
          {dragged ? <CardBody prospect={dragged} lifted /> : null}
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

function Column({ stage, filters, counts, found, moves, canDrag, dropTarget, collapsible = false, dragging = false, fromRight }: {
  stage: Stage;
  filters: ProspectFilters;
  counts: Counts | undefined;
  found: Prospect[] | null;
  moves: Record<string, Move>;
  canDrag: (prospect: Prospect) => boolean;
  dropTarget: boolean;
  collapsible?: boolean;
  dragging?: boolean;
  /** In Arabic, the column's place counted from the right end of the strip. */
  fromRight?: number;
}) {
  const fill = useFilledBoardText();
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
  const look = stageLook(stage);
  const name = fill(stage.name);
  const listId = `board-column-${stage.slug}`;

  return (
    <section ref={setNodeRef} aria-label={name} data-board-column={stage.slug}
      dir={fromRight === undefined ? undefined : "rtl"} style={fromRight === undefined ? undefined : { order: -fromRight }}
      className={cn(
        "shrink-0 self-start rounded-xl border border-line bg-soft transition-colors",
        collapsible && !shown ? "w-56" : "w-[272px]",
        isOver && "ring-2 ring-primary/40",
        dragging && !dropTarget && "opacity-60",
      )}>
      <header className="flex items-center justify-between gap-2 px-3 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <StatusBadge tone={look.tone} dot={look.dot}>{name}</StatusBadge>
          {count === undefined ? <Skeleton className="h-4 w-5" />
            : <span className="font-mono text-[11px] text-t3" aria-label={fill(count === 1 ? "1 lead" : "{count} leads", { count })}>{count}</span>}
        </div>
        {collapsible && (
          <Button type="button" variant="ghost" size="compact" aria-expanded={shown} aria-controls={listId}
            aria-label={fill(shown ? "Hide {stage}" : "Show {stage}", { stage: name })} onClick={() => setShown(!shown)}>
            {shown ? <ChevronDown className="size-3.5" aria-hidden="true" /> : <ChevronRight className="size-3.5 rtl:-scale-x-100" aria-hidden="true" />}
            {fill(shown ? "Hide · control" : "Show · control")}
          </Button>
        )}
      </header>
      {collapsible && (
        <p className="m-0 -mt-1 px-3 pb-2 text-[11.5px] text-t3">
          {fill(stage.kind === "lost" ? "Read-only. Drop a card here to mark it lost." : "Read-only. Only a conversion moves a lead here.")}
        </p>
      )}
      {shown && (
        <div id={listId} role="list" aria-label={fill("{stage} leads", { stage: name })} className="flex min-h-[80px] flex-col gap-2 px-2 pb-2">
          {arrivals.map((item) => (
            <ProspectCard key={item.prospect.id} prospect={item.prospect} draggable={draggable(item.prospect)} />
          ))}
          {found !== null
            ? rows?.map((prospect) => <ProspectCard key={prospect.id} prospect={prospect} draggable={draggable(prospect)} />)
            : Array.from({ length: pages }, (_, index) => (
              <ColumnPage key={index + 1} stage={stage.slug} page={index + 1} filters={filters} moves={moves} draggable={draggable} />
            ))}
          {count === 0 && <p className="m-0 py-4 text-center text-[12px] text-t3">{fill("No leads")}</p>}
          {found === null && last.currentData?.next && (
            <Button type="button" variant="ghost" size="compact" className="w-full" disabled={last.isFetching}
              aria-label={fill("Show more in {stage}", { stage: name })} onClick={() => setPages(pages + 1)}>
              {fill("Show more")}
            </Button>
          )}
        </div>
      )}
    </section>
  );
}

/** One page (50 cards) of a column; a card moved on screen is drawn by its target column instead. */
function ColumnPage({ stage, page, filters, moves, draggable }: {
  stage: string;
  page: number;
  filters: ProspectFilters;
  moves: Record<string, Move>;
  draggable: (prospect: Prospect) => boolean;
}) {
  const tx = useBoardText();
  const { currentData, isError, error } = useGetProspectsQuery({ ...filters, stage, page });
  if (isError) return <p role="alert" className="m-0 py-2 text-[12px] text-bad">{tx(crmErrorText(error))}</p>;
  if (!currentData) return <><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /></>;
  return (
    <>
      {currentData.results.filter((prospect) => !moves[prospect.id]).map((prospect) => (
        <ProspectCard key={prospect.id} prospect={prospect} draggable={draggable(prospect)} />
      ))}
    </>
  );
}

/** Dragged from anywhere on it; the grip is the keyboard's handle. */
function ProspectCard({ prospect, draggable }: { prospect: Prospect; draggable: boolean }) {
  const fill = useFilledBoardText();
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, isDragging } = useDraggable({
    id: prospect.id, data: { prospect }, disabled: !draggable,
  });
  return (
    <div ref={setNodeRef} role="listitem" data-board-card={prospect.id} {...(draggable ? listeners : {})} className={cn(isDragging && "opacity-50")}>
      <CardBody prospect={prospect} draggable={draggable}
        handle={draggable && (
          <Button variant="ghost" size="icon" ref={setActivatorNodeRef} {...attributes} aria-roledescription={fill("draggable lead")}
            aria-label={fill("Move {name}", { name: prospect.name })} className="-m-1 size-6 shrink-0 cursor-grab text-t3">
            <GripVertical className="size-4" aria-hidden="true" />
          </Button>
        )} />
    </div>
  );
}

function CardBody({ prospect, draggable = false, lifted = false, handle }: {
  prospect: Prospect;
  draggable?: boolean;
  lifted?: boolean;
  handle?: React.ReactNode;
}) {
  const tx = useBoardText();
  const { language } = useT();
  const next = prospect.next_follow_up;
  const look = next ? nextLook(next, language, tx) : null;
  return (
    <div data-board-overlay={lifted ? prospect.id : undefined} className={cn(
      "flex flex-col gap-1.5 rounded-[10px] border border-line bg-surface p-3",
      draggable && "cursor-move hover:border-line-panel",
      lifted && "cursor-grabbing shadow-float",
    )}>
      <div className="flex items-start justify-between gap-2">
        <Link to={`/crm/leads/${prospect.id}`} dir="auto" className="min-w-0 break-words text-[13.5px] font-semibold text-t1 hover:underline">
          {prospect.name}
        </Link>
        {handle}
      </div>
      {prospect.brand_name && <p dir="auto" className="m-0 break-words text-start text-[12px] text-t3">{prospect.brand_name}</p>}
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 border-t border-line pt-2 text-[12px]">
        <span dir="auto" className="min-w-0 truncate text-t2">{prospect.assignee_name ?? tx("Unassigned")}</span>
        {look ? (
          <span className={cn("flex gap-1 whitespace-nowrap", look.tone === "text-t1" ? "text-t3" : look.tone)}>
            {look.where && <><span>{look.where}</span><span aria-hidden="true">·</span></>}<span>{look.when}</span>
          </span>
        ) : <span className="whitespace-nowrap text-t3">{tx("No next step")}</span>}
      </div>
    </div>
  );
}
