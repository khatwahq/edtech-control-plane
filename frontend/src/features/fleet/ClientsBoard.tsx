import {
  DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent,
} from "@dnd-kit/core";
import { SortableContext, arrayMove, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { Link, useNavigate } from "react-router";
import { AlertTriangle, Lock, RefreshCw, Search, Server, Users } from "lucide-react";
import { type MouseEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { countedAr } from "@/components/crm/countedNoun";
import { spokenColumnDrag } from "@/components/crm/spokenDrag";
import { Num } from "@/components/ds/Num";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { Tooltip } from "@/components/ui/tooltip";
import { rateText } from "@/features/finance/format";
import { useT } from "@/i18n";
import { formatInstantDayIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { SUSPENSION_STATE_TEXT } from "./suspensionCodes";
import { useGetSuspensionQuery } from "./suspensionApi";
import { clientPagePath } from "./clientPath";
import { type Client, type ClientSummary, type HealthStatus, useGetClientSummaryQuery } from "./fleetApi";
import { ALL_IDS, DEFAULT_COLUMNS, FOLDED, PAGE_SIZES, activeFilters, byId, gridOf, type ColumnId, type FilterDraft } from "./clientsBoardData";
import { initialsOf } from "./hub/hubData";
import { Cut } from "./hub/parts";
import { CLIENT_STATUS_LABELS, ELIGIBILITY_TEXT, KIND_LABELS, POLICY_LABELS, STAGE_LABELS, labelOf, options } from "./labels";

/* ------------------------------------------------------------------ small pieces */

/** A piece the board draws but nothing backs yet: in its place, disabled, with a short "Soon" tooltip (never hidden or moved). */
export function SoonButton({ children, className, variant = "secondary", size, label }: {
  children: ReactNode; className?: string; variant?: "secondary" | "default" | "ghost"; size?: "compact"; label?: string;
}) {
  const tx = useBoardText();
  return (
    <Tooltip content={tx("Soon")}>
      <Button type="button" variant={variant} size={size} aria-disabled="true" aria-label={label} onClick={(event) => event.preventDefault()}
        className={cn("cursor-not-allowed hover:bg-transparent", variant === "secondary" && "hover:bg-surface", variant === "default" && "hover:brightness-100", className)}>
        {children}
      </Button>
    </Tooltip>
  );
}

function Soon({ children, className }: { children: ReactNode; className?: string }) {
  const tx = useBoardText();
  return <Tooltip content={tx("Soon")}><span tabIndex={0} aria-disabled="true" className={cn("inline-flex cursor-not-allowed", className)}>{children}</span></Tooltip>;
}

const ICON = { width: 14, height: 14, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.75, strokeLinecap: "round", strokeLinejoin: "round", "aria-hidden": true, className: "shrink-0" } as const;
export const DownloadIcon = () => <svg {...ICON}><path d="M12 4v11M7 11l5 5 5-5M4 20h16" /></svg>;
export const FilterIcon = () => <svg {...ICON}><path d="M4 5h16l-6 8v6l-4-2v-4z" /></svg>;
export const ColumnsIcon = () => <svg {...ICON}><path d="M4 7h10M18 7h2M4 17h2M10 17h10" /><circle cx="16" cy="7" r="2" /><circle cx="8" cy="17" r="2" /></svg>;
const MoreIcon = () => <svg {...ICON}><path d="M5 12h.01M12 12h.01M19 12h.01" /></svg>;
const GripIcon = () => <svg {...ICON}><path d="M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01" /></svg>;

/** A one-line mono hint ("/") in a small key cap. */
const Kbd = ({ children }: { children: ReactNode }) => (
  <span dir="ltr" className="inline-block rounded-[5px] border border-line-panel bg-soft px-1.5 py-0.5 font-mono text-[11px] text-t3 [unicode-bidi:isolate]">{children}</span>
);

/* ------------------------------------------------------------------ columns */

/* ------------------------------------------------------------------ header and toolbar */

export function StatusTabs({ tabs, value, onChange, label, dim }: {
  tabs: { value: string; name: string; count: number | undefined }[]; value: string; onChange: (value: string) => void; label: string; dim?: boolean;
}) {
  return (
    <div role="group" aria-label={label} className={cn("inline-flex gap-0.5 rounded-lg bg-soft p-0.5", dim && "opacity-55")}>
      {tabs.map((tab) => {
        const on = tab.value === value;
        return (
          <Button key={tab.value} type="button" variant="bare" size="bare" aria-pressed={on} onClick={() => onChange(tab.value)}
            className={cn("h-5 gap-1.5 rounded-[6px] px-2.5 text-[12.5px]", on ? "border-line bg-surface font-semibold text-t1 shadow-seg" : "border-transparent font-medium text-t3")}>
            {tab.name}
            {tab.count !== undefined && <Num className="font-mono text-[11px] font-normal text-t3">{tab.count}</Num>}
          </Button>
        );
      })}
    </div>
  );
}

/** The search box: a 280 px field with the "/" key cap. It searches as you type (300 ms), or on Enter; "/" focuses it. */
export function SearchBox({ value, onSearch, label, placeholder, className, mayType = () => true }: {
  value: string; onSearch: (value: string) => void; label: string; placeholder: string; className?: string;
  /** Whether this text may be searched while it is typed; other text waits for Enter (the start of a phone number). */
  mayType?: (text: string) => boolean;
}) {
  const [text, setText] = useState(value);
  const input = useRef<HTMLInputElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const latest = useRef(onSearch);
  latest.current = onSearch;
  // The search this box last sent: when the URL catches up with it, the box keeps what was typed since.
  const sent = useRef<string | null>(null);
  const send = (next: string) => { sent.current = next; latest.current(next); };
  useEffect(() => {
    if (value !== sent.current) { clearTimeout(timer.current); setText(value); }
    sent.current = null;
  }, [value]);
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
      if (target && (/^(input|textarea|select)$/i.test(target.tagName) || target.isContentEditable)) return;
      event.preventDefault();
      input.current?.focus();
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return (
    <form role="search" className={cn("flex h-8 w-[280px] items-center gap-2 rounded-md border border-line-panel bg-surface px-2.5 focus-within:border-primary", className)}
      onSubmit={(event) => { event.preventDefault(); clearTimeout(timer.current); if (text.trim() !== value) send(text.trim()); }}>
      <Search aria-hidden="true" className="sr-only" />
      <Input ref={input} type="search" name="search" aria-label={label} placeholder={placeholder} value={text} maxLength={100}
        onChange={(event) => {
          const next = event.target.value;
          setText(next);
          clearTimeout(timer.current);
          if (next.trim() !== value && mayType(next)) timer.current = setTimeout(() => send(next.trim()), 300);
        }}
        className="h-auto min-w-0 flex-1 appearance-none rounded-none border-0 bg-transparent p-0 text-[13.5px] ar:text-[14px] text-t1 shadow-none placeholder:text-t3 focus-visible:ring-0 [&::-webkit-search-cancel-button]:hidden" />
      <Kbd>/</Kbd>
    </form>
  );
}

/* ------------------------------------------------------------------ menus */

/** The menu panel: 320 px, a hairline, radius 12, the float shadow, 14 px inside. */
const PANEL = "flex w-[320px] max-w-[calc(100vw-32px)] flex-col gap-3 rounded-xl border border-line-panel bg-popover p-3.5 text-t1 shadow-float";
const MENU_ROW = "flex h-8 items-center gap-2.5 px-1 text-[13.5px] text-t1";
const MENU_HEAD = "px-1 pb-0.5 pt-1.5 text-[12px] font-medium text-t3";

const NONE: FilterDraft = { stage: "", status: "", support_policy: "", kind: "", health: "", updates_blocked: "" };

export function FilterMenu({ values, search, readsHealth, onApply }: { values: FilterDraft; search: string; readsHealth: boolean; onApply: (next: FilterDraft) => void }) {
  const tx = useBoardText();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(values);
  const active = activeFilters(values);
  // "Show N clients": the server's count for the draft, with the same search (asked only while the menu is open)
  const shown = useGetClientSummaryQuery({ ...draft, search, page: 1, page_size: 1 }, { skip: !open }).currentData?.count;
  // one stage at a time, as the API filters it: UAT or Live (the stage), Stopped (the status)
  const stages: [string, string, boolean, Partial<FilterDraft>][] = [
    ["UAT", "uat", draft.stage === "uat", { stage: "uat", status: "active" }],
    ["Live", "live", draft.stage === "live", { stage: "live", status: "active" }],
    ["Stopped", "suspended", draft.status === "suspended", { stage: "", status: "suspended" }],
  ];
  const healths = draft.health.split(",").filter(Boolean);
  const setHealth = (key: string, on: boolean) => setDraft({ ...draft, health: (on ? [...healths, key] : healths.filter((other) => other !== key)).join(",") });
  return (
    <Popover open={open} onOpenChange={(next) => { if (next) setDraft(values); setOpen(next); }}>
      <PopoverTrigger asChild>
        <Button type="button" variant="secondary" aria-label={active ? `${tx("Filter")}, ${active} ${tx("active · rule")}` : undefined}>
          <FilterIcon />{tx("Filter")}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" sideOffset={6} className={PANEL} aria-label={tx("Filter clients")}>
        <div className="flex items-center gap-2">
          <span className="text-[14px] font-semibold text-t1">{tx("Filter clients")}</span>
          <span className="ms-auto text-[12px] text-t3">{activeFilters(draft)} {tx("active · rule")}</span>
        </div>
        <div className={MENU_HEAD}>{tx("Stage")}</div>
        {stages.map(([name, key, on, change]) => (
          <label key={key} className={MENU_ROW}>
            <Checkbox checked={on} onCheckedChange={(next) => setDraft({ ...draft, ...(next ? change : { stage: "", status: "" }) })} aria-label={tx(name)} />
            <span>{tx(name)}</span>
          </label>
        ))}
        <div className={MENU_HEAD}>{tx("Health")}</div>
        {(["healthy", "warn", "down"] as const).map((key) => (
          <label key={key} title={readsHealth ? undefined : tx("Not allowed for your role")} className={cn(MENU_ROW, !readsHealth && "opacity-55")}>
            <Checkbox checked={healths.includes(key)} disabled={!readsHealth} onCheckedChange={(on) => setHealth(key, on === true)} aria-label={tx(HEALTH_WORD[key])} /><span>{tx(HEALTH_WORD[key])}</span>
          </label>
        ))}
        <div className={MENU_HEAD}>{tx("Support policy")}</div>
        <div className="px-1">
          <SelectField aria-label={tx("Support policy")} value={draft.support_policy} onValueChange={(next) => setDraft({ ...draft, support_policy: next })}
            className="h-8 w-full rounded-md border-line-panel text-[13.5px]"
            options={[{ value: "", label: tx("Any policy") }, ...options(POLICY_LABELS).map(([value, label]) => ({ value, label: tx(label) }))]} />
        </div>
        <div className={MENU_HEAD}>{tx("Kind")}</div>
        <div className="px-1">
          <SelectField aria-label={tx("Kind")} value={draft.kind} onValueChange={(next) => setDraft({ ...draft, kind: next })}
            className="h-8 w-full rounded-md border-line-panel text-[13.5px]"
            options={[{ value: "", label: tx("Any kind") }, ...options(KIND_LABELS).map(([value, label]) => ({ value, label: tx(label) }))]} />
        </div>
        <div className={MENU_HEAD}>{tx("Show only")}</div>
        <Soon><span className={cn(MENU_ROW, "w-full")}><Switch checked={false} disabled={false} aria-disabled="true" tabIndex={-1} className="pointer-events-none" aria-label={tx("Has a balance due")} /><span>{tx("Has a balance due")}</span></span></Soon>
        <label className={MENU_ROW}><Switch checked={draft.updates_blocked === "true"} onCheckedChange={(on) => setDraft({ ...draft, updates_blocked: on ? "true" : "" })} aria-label={tx("Updates blocked")} /><span>{tx("Updates blocked")}</span></label>
        <div className="flex items-center gap-2 border-t border-line pt-3">
          <Button type="button" variant="ghost" size="compact" onClick={() => setDraft(NONE)}>{tx("Clear all")}</Button>
          <Button type="button" size="compact" className="ms-auto" onClick={() => { onApply(draft); setOpen(false); }}>
            {tx("Show")}{shown === undefined ? "" : ` ${shown}`} {tx(shown === 1 ? "client" : "clients · control")}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function ColumnItem({ id, shown, onToggle }: { id: ColumnId; shown: boolean; onToggle: () => void }) {
  const tx = useBoardText();
  const column = byId(id);
  const sortable = useSortable({ id, disabled: column.locked || column.soon });
  const row = (
    <div ref={sortable.setNodeRef} style={{ transform: CSS.Transform.toString(sortable.transform), transition: sortable.transition }}
      className={cn(MENU_ROW, "w-full", sortable.isDragging && "relative z-10 bg-soft")}>
      <Checkbox checked={column.soon ? false : shown} disabled={column.locked || column.soon} onCheckedChange={onToggle} aria-label={tx(column.menu)} className={column.locked ? "disabled:opacity-100" : undefined} />
      <span>{tx(column.menu)}</span>
      {column.locked ? <Lock aria-hidden="true" strokeWidth={1.75} className="size-3 text-t3" /> : null}
      <span className="ms-auto flex">
        {column.locked ? null : column.soon ? <span className="text-t3"><GripIcon /></span> : (
          <Button type="button" variant="bare" size="bare" aria-label={`${tx("Move")} ${tx(column.menu)}`} className="cursor-grab touch-none text-t3" {...sortable.attributes} {...sortable.listeners}><GripIcon /></Button>
        )}
      </span>
    </div>
  );
  return column.soon ? <Soon className="w-full">{row}</Soon> : row;
}

export function ColumnsMenu({ order, shown, onOrder, onShown }: {
  order: ColumnId[]; shown: ColumnId[]; onOrder: (next: ColumnId[]) => void; onShown: (next: ColumnId[]) => void;
}) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  const sensors = useSensors(useSensor(PointerSensor), useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }));
  function dragEnd({ active, over }: DragEndEvent) {
    if (!over || active.id === over.id) return;
    const from = order.indexOf(active.id as ColumnId);
    const to = order.indexOf(over.id as ColumnId);
    if (from >= 0 && to > 0) onOrder(arrayMove(order, from, to)); // Client always stays first
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild><Button type="button" variant="secondary"><ColumnsIcon />{tx("Columns")}</Button></PopoverTrigger>
      <PopoverContent align="start" sideOffset={6} className={PANEL} aria-label={tx("Columns")}>
        <div className="flex items-center gap-2">
          <span className="text-[14px] font-semibold text-t1">{tx("Columns")}</span>
          <span className="ms-auto text-[12px] text-t3">{shown.length} {tx("of · rule")} {ALL_IDS.length} {tx("shown")}</span>
        </div>
        <DndContext accessibility={spokenColumnDrag(fill, (id) => fill(byId(id as ColumnId).menu), order)} sensors={sensors} collisionDetection={closestCenter} onDragEnd={dragEnd}>
          <SortableContext items={order} strategy={verticalListSortingStrategy}>
            {order.map((id) => (
              <ColumnItem key={id} id={id} shown={shown.includes(id)}
                onToggle={() => onShown(shown.includes(id) ? shown.filter((other) => other !== id) : [...shown, id])} />
            ))}
          </SortableContext>
        </DndContext>
        <div className="flex items-center gap-2 border-t border-line pt-3">
          <Button type="button" variant="ghost" size="compact" onClick={() => { onOrder(ALL_IDS); onShown(DEFAULT_COLUMNS); }}>{tx("Reset")}</Button>
          <Button type="button" size="compact" className="ms-auto" onClick={() => setOpen(false)}>{tx("Done")}</Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

/* ------------------------------------------------------------------ selection bar */

export function BoardSelectionBar({ count, onClear, children }: { count: number; onClear: () => void; children: ReactNode }) {
  const tx = useBoardText();
  if (!count) return null;
  return (
    <div role="region" aria-label={tx("Selected rows")} className="flex min-h-[46px] flex-wrap items-center gap-3 rounded-lg border border-blue-tint-edge bg-blue-tint px-3.5 py-1.5">
      <span className="text-[13.5px] ar:text-[14px] font-semibold text-primary-text"><Num>{count}</Num> {tx("selected · rule")}</span>
      <span className="ms-2 inline-flex flex-wrap gap-2 max-sm:ms-0">
        <SoonButton size="compact">{tx("Send reminder")}</SoonButton>
        <SoonButton size="compact"><DownloadIcon />{tx("Export")}</SoonButton>
        {children}
      </span>
      <Button type="button" variant="ghost" size="compact" className="ms-auto" aria-label={`${tx("Clear selection")} (${count})`} onClick={onClear}>{tx("Clear selection")}</Button>
    </div>
  );
}

/* ------------------------------------------------------------------ rows */

const HEALTH_DOT: Record<HealthStatus, string> = { healthy: "bg-success", warn: "bg-warning", down: "bg-bad", unknown: "bg-t3", maintenance: "bg-t3" };
const HEALTH_WORD: Record<HealthStatus, string> = { healthy: "Healthy", warn: "Warning", down: "Down", unknown: "Unknown", maintenance: "Maintenance" };

const DASH = <span className="text-t3">—</span>;

/** A part the viewer's role may not read: said, not shown as empty. */
function NotAllowed() {
  const tx = useBoardText();
  return <Tooltip content={tx("Not allowed for your role")}><span tabIndex={0} aria-label={tx("Not allowed for your role")} className="inline-flex text-t3"><Lock aria-hidden="true" strokeWidth={1.75} className="size-3" /></span></Tooltip>;
}

function HealthCell({ client }: { client: ClientSummary }) {
  const tx = useBoardText();
  if (client.health.hidden) return <NotAllowed />;
  const { status } = client.health;
  if (!status) return DASH;
  return <span className="flex items-center gap-[7px] whitespace-nowrap text-meta text-t2"><span aria-hidden="true" className={cn("size-[7px] shrink-0 rounded-full", HEALTH_DOT[status])} />{tx(HEALTH_WORD[status])}</span>;
}

function VersionCell({ client }: { client: ClientSummary }) {
  const tx = useBoardText();
  if (client.version_running.hidden) return <NotAllowed />;
  const { running, versions } = client.version_running;
  // running is the one version they all run: null when they run several, which is not the same as none
  if (!running) return versions.length > 1 ? <span title={versions.join(", ")} className="truncate text-[12px] text-t2">{tx("Several versions")}</span> : DASH;
  return <span title={running} className="flex min-w-0 max-w-full"><Mono className="min-w-0 truncate text-[12px] text-t2">{running}</Mono></span>;
}

function SupportCell({ client }: { client: ClientSummary }) {
  const tx = useBoardText();
  if (client.share.hidden) return <NotAllowed />;
  const { model, rate_bp, rates_bp } = client.share;
  if (!model) return <span className="text-meta text-t3">{tx("None")}</span>;
  if (model === "flat") return <StatusBadge>{tx("Paid · control")}</StatusBadge>;
  if (rate_bp !== null) return <StatusBadge><span>{`${tx("Share")} ${rateText(rate_bp)}%`}</span></StatusBadge>;
  // several rates by the number of students, or a contract with no single rate
  return <StatusBadge><span title={rates_bp.map((rate) => `${rateText(rate)}%`).join(", ") || undefined}>{tx("Share")}</span></StatusBadge>;
}

function PackageCell({ client }: { client: ClientSummary }) {
  const tx = useBoardText();
  if (client.package.hidden) return <NotAllowed />;
  const { package: chosen, custom, outdated } = client.package;
  if (!chosen && !custom) return DASH;
  const name = chosen ? chosen.name : tx("Custom features");
  return (
    <span className="flex min-w-0 flex-col">
      <span title={name} className="truncate text-meta text-t2">{name}</span>
      {outdated && <span className="truncate text-[12px] text-warn-text">{tx("Older version of the package")}</span>}
    </span>
  );
}

/** The same truth as the sheet (Supervisor 22:35): "Suspension pending" until the file is installed everywhere. */
function usePendingSuspension(client: Client) {
  const { currentData } = useGetSuspensionQuery(client.id, { skip: client.status === "archived" });
  const pending = currentData && currentData.client === client.id && ["suspension_pending", "unsuspension_pending"].includes(currentData.state);
  return pending ? SUSPENSION_STATE_TEXT[currentData.state] : null;
}

function PendingSuspension({ client }: { client: Client }) {
  const tx = useBoardText();
  const pending = usePendingSuspension(client);
  return pending ? <span className="text-[12px] text-bad">{tx(pending)}</span> : null;
}

function StageCell({ client }: { client: Client }) {
  const tx = useBoardText();
  if (usePendingSuspension(client)) {
    // the column has room for one word; the whole of it is under the name
    return <StatusBadge tone="bad">{tx("Pending")}</StatusBadge>;
  }
  if (client.status === "archived") return <StatusBadge>{tx(CLIENT_STATUS_LABELS.archived)}</StatusBadge>;
  if (client.status === "suspended") return <StatusBadge>{tx("Stopped")}</StatusBadge>;
  const tone: BadgeTone = client.stage === "live" ? "ok" : "blue";
  return <StatusBadge tone={tone}>{tx(labelOf(STAGE_LABELS, client.stage))}</StatusBadge>;
}

function UpdatesCell({ client }: { client: Client }) {
  const tx = useBoardText();
  const allowed = client.update_eligibility?.allowed;
  return (
    <>
      {allowed ? <StatusBadge tone="ok" dot>{tx("Allowed")}</StatusBadge> : <StatusBadge dot>{tx("Blocked")}</StatusBadge>}
      <span className="sr-only">{tx(ELIGIBILITY_TEXT[client.update_eligibility?.reason] ?? "")}</span>
    </>
  );
}

/** On a phone a row is the client, its stage and the menu; health and version go under the name. */
const PHONE_COLUMNS: ColumnId[] = ["client", "stage"];
/** Under 1180 px the version and the package go under the name. */
const GRID = "grid grid-cols-(--columns) max-[1180px]:grid-cols-(--narrow) max-[640px]:grid-cols-(--phone)";
const dropped = (id: ColumnId) => cn(FOLDED.includes(id) && "max-[1180px]:hidden", !PHONE_COLUMNS.includes(id) && "max-[640px]:hidden");
const HEAD = "flex min-w-0 items-center gap-1 whitespace-nowrap text-[12px] font-medium text-t3";

export function ClientsTableHead({ order, shown, selectable, all, onAll, sort, sortable, onSort, label }: {
  order: ColumnId[]; shown: ColumnId[]; selectable: boolean; all: boolean | "indeterminate"; onAll: (on: boolean) => void;
  /** Every client is on this page, so they can be put in order here. */
  sortable: boolean;
  sort: "" | "asc" | "desc"; onSort: () => void; label: string;
}) {
  const tx = useBoardText();
  return (
    <div role="row" className={cn(GRID, "gap-x-3 border-b border-line px-3.5 py-2.5 max-[640px]:hidden")} style={gridOf(order, shown, selectable)}>
      {selectable && <div className="flex items-center"><Checkbox checked={all} onCheckedChange={(next) => onAll(next === true)} aria-label={tx("Select all rows on this page")} /></div>}
      {order.filter((id) => shown.includes(id)).map((id) => {
        const column = byId(id);
        const text = tx(column.head);
        if (id === "client" && sortable) {
          return (
            <div key={id} role="columnheader" aria-sort={sort === "asc" ? "ascending" : sort === "desc" ? "descending" : "none"} className={HEAD}>
              <Button type="button" variant="bare" size="bare" aria-label={`${label} ${text}`} onClick={onSort} className="gap-1 border-0 text-[12px] font-medium leading-[normal] text-t3">
                {text}
                {sort ? <span className={cn("text-t2", sort === "desc" && "rotate-180")}>↑</span> : null}
              </Button>
            </div>
          );
        }
        return <div key={id} role="columnheader" className={cn(HEAD, column.align === "end" && "justify-end", dropped(id))}>{text}</div>;
      })}
      <div role="columnheader" className={cn(HEAD, "justify-end")}><span className="sr-only">{tx("Actions")}</span></div>
    </div>
  );
}

export function ClientRow({ client, order, shown, selectable, selected, onSelect }: {
  client: ClientSummary; order: ColumnId[]; shown: ColumnId[]; selectable: boolean; selected: boolean; onSelect: (on: boolean) => void;
}) {
  const tx = useBoardText();
  const { language } = useT();
  const navigate = useNavigate();
  const cells: Record<ColumnId, ReactNode> = {
    client: (
      <div className="flex min-w-0 items-center gap-2.5">
        <span aria-hidden="true" className="flex size-7 flex-none items-center justify-center rounded-full bg-track text-[11px] font-semibold text-t2">{initialsOf(client.name)}</span>
        <div className="flex min-w-0 flex-col gap-px">
          {/* its own direction, so a long Latin name is cut at its end in Arabic too */}
          <span className="flex"><Link dir="auto" title={client.name} to={clientPagePath(client.id)} className="min-w-0 truncate text-[13.5px] ar:text-[14px] font-medium text-t1 hover:underline">{client.name}</Link></span>
          <Cut className="self-start text-[11px] text-t3">{client.slug}</Cut>
          <PendingSuspension client={client} />
          <span className="flex flex-wrap items-center gap-x-2 min-[1180px]:hidden">
            <span className="min-[640px]:hidden"><HealthCell client={client} /></span>
            {shown.includes("version") && !client.version_running.hidden && client.version_running.versions.length > 0 && <VersionCell client={client} />}
            {shown.includes("package") && !client.package.hidden && (client.package.package || client.package.custom) && <PackageCell client={client} />}
          </span>
        </div>
      </div>
    ),
    stage: <div><StageCell client={client} /></div>,
    health: <HealthCell client={client} />,
    version: <div><VersionCell client={client} /></div>,
    next: DASH,
    balance: DASH,
    support: <div><SupportCell client={client} /></div>,
    updates: <div><UpdatesCell client={client} /></div>,
    package: <PackageCell client={client} />,
    domain: client.domain ? <Mono className="min-w-0 truncate text-[12px] text-t2">{client.domain}</Mono> : DASH,
    created: <span className="text-[12.5px] text-t2">{formatInstantDayIn(client.created_at, language)}</span>,
  };
  /** Anywhere on the row opens the client, as its name does; its own controls, and text being selected, do not. */
  const open = (event: MouseEvent<HTMLDivElement>) => {
    const target = event.target as Element;
    if (!event.currentTarget.contains(target) || target.closest("a, button, label, [role=checkbox]")) return; // a menu's click arrives here too
    if (event.metaKey || event.ctrlKey || event.shiftKey || window.getSelection()?.toString()) return;
    void navigate(clientPagePath(client.id));
  };
  return (
    <div role="row" onClick={open} aria-selected={selectable ? selected : undefined} className={cn(GRID, "cursor-pointer hover:bg-soft min-h-[52px] items-center gap-x-3 rounded-lg px-3.5 max-[1180px]:py-2.5", selected && "bg-blue-tint")}
      style={gridOf(order, shown, selectable)}>
      {selectable && <div className="flex items-center"><Checkbox checked={selected} onCheckedChange={(next) => onSelect(next === true)} aria-label={tx("Select {name}").replace("{name}", client.name)} /></div>}
      {order.filter((id) => shown.includes(id)).map((id) => <div key={id} role="cell" className={cn("flex min-w-0 items-center [&>*]:min-w-0", dropped(id))}>{cells[id]}</div>)}
      <div role="cell" className="flex min-w-0 items-center justify-end">
        <DropdownMenu modal={false}>
          <DropdownMenuTrigger asChild>
            <Button type="button" variant="ghost" size="bare" aria-label={`${tx("More")}: ${client.name}`} className="size-6 px-0"><MoreIcon /></Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem asChild><Link to={clientPagePath(client.id)}>{tx("Open client")}</Link></DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </div>
  );
}

/** Rows that keep their shape while the list loads, so nothing jumps. */
export function SkeletonRows({ order, shown, selectable }: { order: ColumnId[]; shown: ColumnId[]; selectable: boolean }) {
  const widths = ["60%", "48%", "64%", "44%", "56%"];
  return (
    <div role="status" aria-busy="true" className="flex flex-col gap-0.5 pt-1">
      {widths.map((width) => (
        <div key={width} className={cn(GRID, "h-[52px] items-center gap-x-3 px-3.5")} style={gridOf(order, shown, selectable, true)}>
          {selectable && <Skeleton aria-hidden className="size-4 rounded-[4px]" />}
          {order.filter((id) => shown.includes(id)).map((id) => id === "client"
            ? <div key={id} className="flex items-center gap-2.5"><Skeleton aria-hidden className="size-[26px] rounded-full" /><Skeleton aria-hidden className="h-3 rounded-md" style={{ width }} /></div>
            : <Skeleton key={id} aria-hidden className={cn("h-3 w-16 rounded-md", dropped(id), id === "stage" && "h-[18px] w-11 rounded-[9px]")} />)}
        </div>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ footer */

function pageItems(current: number, total: number): (number | "…")[] {
  const keep = [...new Set([1, total, current - 1, current, current + 1])].filter((page) => page >= 1 && page <= total).sort((a, b) => a - b);
  const out: (number | "…")[] = [];
  keep.forEach((page, index) => { if (index && page - keep[index - 1]! > 1) out.push("…"); out.push(page); });
  return out;
}

export function TableFooter({ page, pageSize, rows, count, hasPrevious, hasNext, onPage, onPageSize }: {
  onPageSize: (size: string) => void; page: number; pageSize: number; rows: number; count: number; hasPrevious: boolean; hasNext: boolean; onPage: (page: number) => void;
}) {
  const { language } = useT();
  const tx = useBoardText();
  const total = Math.max(1, Math.ceil(count / pageSize));
  const first = rows ? (page - 1) * pageSize + 1 : 0;
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-3 border-t border-line px-3.5 py-3 text-[12.5px] text-t3">
      <span>{first}–{first + Math.max(0, rows - 1)} {tx("of · rule")} {(language === "ar" && countedAr("clients", count)) || `${count} ${tx(count === 1 ? "client" : "clients · rule")}`}</span>
      <span className="ms-auto inline-flex flex-wrap items-center gap-2.5">
        <SelectField aria-label={tx("Rows per page")} value={String(pageSize)} onValueChange={onPageSize} className="h-8 w-[132px] ar:w-[152px] rounded-md border-line-panel text-[13.5px]"
          options={PAGE_SIZES.map((size) => ({ value: size, label: `${size} ${tx("per page")}` }))} />
        <Button type="button" variant="secondary" size="compact" disabled={!hasPrevious} onClick={() => onPage(page - 1)}>{tx("Previous")}</Button>
        <span className="inline-flex gap-0.5">
          {pageItems(page, total).map((item, index) => item === "…"
            ? <span key={`gap-${index}`} className="inline-flex h-[26px] min-w-[26px] items-center justify-center font-mono text-[12.5px] text-t3">…</span>
            : (
              <Button key={item} type="button" variant="bare" size="bare" aria-current={item === page ? "page" : undefined} aria-label={`${tx("Page")} ${item}`} onClick={() => onPage(item)}
                className={cn("h-[26px] min-w-[26px] rounded-[6px] px-1.5 font-mono text-[12.5px] [direction:ltr]", item === page ? "bg-blue-tint font-semibold text-primary-text" : "font-medium text-t3")}>{item}</Button>
            ))}
        </span>
        <Button type="button" variant="secondary" size="compact" disabled={!hasNext} onClick={() => onPage(page + 1)}>{tx("Next")}</Button>
      </span>
    </div>
  );
}

/* ------------------------------------------------------------------ states */

/** "No clients yet" and "No client matches": a dashed box with an icon tile, a title, a sentence and the way out. */
export function ClientsEmpty({ icon, title, text, actions }: { icon: "users" | "search" | "server"; title: string; text: string; actions: ReactNode }) {
  const Icon = { users: Users, search: Search, server: Server }[icon];
  return (
    <div className="rounded-xl border border-dashed border-line-panel">
      <div className="flex flex-col items-center gap-3 px-5 py-[34px] text-center">
        <span aria-hidden="true" className="flex size-12 items-center justify-center rounded-[14px] bg-track text-t2"><Icon strokeWidth={1.75} className="size-5" /></span>
        <h2 className="m-0 text-[16px] font-semibold text-t1">{title}</h2>
        <p className="m-0 max-w-[380px] text-[13px] leading-[1.7] text-t3">{text}</p>
        <div className="flex gap-2 pt-1">{actions}</div>
      </div>
    </div>
  );
}

/** The list could not be loaded: the board's red card with the way to try again; the last good rows stay under it, dimmed. */
export function ClientsError({ title, text, detail, retry }: { title?: string; /** What to say when it is not a connection problem. */ text?: string; detail: string; retry: () => void }) {
  const tx = useBoardText();
  return (
    <div role="alert" className="flex items-start gap-3.5 rounded-lg bg-bad-tint p-4">
      <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center rounded-[9px] bg-bad-tint text-bad"><AlertTriangle strokeWidth={1.75} className="size-[18px]" /></span>
      <div className="flex flex-1 flex-col gap-[5px]">
        <span className="text-[14.5px] font-semibold text-bad">{title ?? tx("We could not load clients")}</span>
        <span className="text-[12.5px] leading-[1.65] text-t2">{text ?? tx("Your data is safe. This is a connection problem on our side.")}</span>
        {detail ? <span className="text-[12px] text-t3">{detail}</span> : null}
      </div>
      <Button type="button" size="compact" onClick={retry}><RefreshCw aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Try again")}</Button>
    </div>
  );
}

