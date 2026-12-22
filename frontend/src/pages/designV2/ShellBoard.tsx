import type { ReactNode } from "react";
import { Bell, Contact, Landmark, Pencil, Search, Server, SlidersHorizontal, Sun, Target, Users, Plus, ArrowRight, type LucideIcon } from "lucide-react";

import { BrandMark } from "@/components/brand/BrandMark";
import { Kbd } from "@/components/ds/Kbd";
import { KpiStrip } from "@/components/ds/KpiStrip";
import { ListRow } from "@/components/ds/ListRow";
import { SidebarRow } from "@/components/layout/SideBarItem";
import { DetailHeader, HomeHeader, ListHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { usePreferences } from "@/i18n";
import { cn } from "@/lib/utils";

import { Board, BoardSection, Caption, Mono } from "./Board";
import { useBoardText } from "./useBoardText";

void Contact; void Users;

type Entry = { icon: LucideIcon; label: string; count?: number; active?: boolean; hover?: boolean };

/** The sidebar as the design draws it: 232 px on Paper, two groups, eight items, the user at the bottom. */
function SidebarFrame({ height, tx, flat }: { height: number; tx: (en: string) => string; flat?: boolean }) {
  const group = (label: string, items: Entry[]) => (
    <>
      <div className="px-2.5 pb-1.5 pt-[18px] text-[11.5px] font-medium text-t3">{tx(label)}</div>
      {items.map((item) => <SidebarRow key={item.label} icon={item.icon} label={tx(item.label)} count={item.count} active={item.active} hover={item.hover} />)}
    </>
  );
  return (
    <aside style={{ height }} className={cn("box-border flex w-[232px] shrink-0 flex-col gap-px bg-canvas px-2.5 py-3.5", !flat && "rounded-none")}>
      <div className="px-2.5 pb-3.5 pt-1.5"><BrandMark sidebar /></div>
      <div className="mb-2.5 flex h-[30px] items-center gap-2 rounded-md bg-track px-2.5 text-[13px] text-t3">
        <Search aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Search")}<span className="ms-auto"><Kbd>⌘K</Kbd></span>
      </div>
      <SidebarRow icon={Sun} label={tx("Today")} active />
      <SidebarRow icon={Bell} label={tx("Inbox")} count={6} />
      {group("Workspace", [{ icon: Users, label: "Clients", count: 11, hover: true }, { icon: Target, label: "Leads", count: 16 }, { icon: Landmark, label: "Finance" }])}
      {group("Fleet", [{ icon: Server, label: "Servers", count: 8 }, { icon: Pencil, label: "Deployments" }])}
      <div className="flex-1" />
      <SidebarRow icon={SlidersHorizontal} label={tx("Settings")} />
      <div className="mt-1.5 flex items-center gap-2.5 px-2.5 py-2">
        <span className="flex size-6 items-center justify-center rounded-full bg-blue-tint text-[11px] font-semibold text-primary-text">MR</span>
        <span className="text-[13.5px] font-medium text-t2">{tx("Moataz")}</span>
      </div>
    </aside>
  );
}

/** The "Shell" board of the Panel v2 design system (DS-4): the sidebar, the three page headers and how they sit together. */
export function ShellBoard() {
  const tx = useBoardText();
  const { theme } = usePreferences();
  const todayHeader = (
    <HomeHeader eyebrow={tx("FRI 18 DEC 2026")} title={tx("Good morning, Moataz")}
      lead={<><span className="font-medium text-t1">{tx("6 things")}</span> {tx("need you today. The fleet is healthy.")}</>}
      actions={<><Button variant="secondary">{tx("New lead")}</Button><Button>{tx("Add client")}</Button></>} />
  );
  const bullets = ["232 px wide, on the Paper background, never a card. The content panel sits next to it with 8 px of Paper around it.", "Active item is a filled row, not a coloured one. Counts are mono and only show when there is something to do.", "Hover is one step lighter than active. Group labels are plain text, never uppercase.", "The k symbol alone is used when the sidebar is collapsed to 56 px.", "In Arabic the whole sidebar moves to the right."];
  const money = (amount: string) => <Mono className="text-[28px] font-semibold tracking-[-0.03em] font-sans">{amount}</Mono>;
  void money;
  return (
    <Board eyebrow={tx("KHATWA CONTROL · DESIGN SYSTEM · BRAND V1")} title={tx("Shell")} subtitle={tx("Sidebar and page headers, and how they sit together.")}
      badge={tx(theme === "dark" ? "English · Dark" : "English · Light")}>
      <BoardSection first title={tx("Sidebar")} note={tx("Two groups, eight items. Search opens the command bar with the keyboard.")}>
        <div className="flex items-start gap-7">
          <div className="overflow-hidden rounded-xl border border-line"><SidebarFrame height={580} tx={tx} /></div>
          <ul className="m-0 flex max-w-[520px] list-disc flex-col gap-2 ps-[18px] text-[13px] leading-[1.7] text-t2">{bullets.map((line) => <li key={line}>{tx(line)}</li>)}</ul>
        </div>
      </BoardSection>

      <BoardSection title={tx("Page header")} note={tx("Three headers cover every screen. One primary button at the end, never more.")}>
        <div><Caption>{tx("Home (the approved Today header)")}</Caption>{todayHeader}</div>
        <div className="border-t border-line pt-[26px]"><Caption>{tx("List page")}</Caption>
          <ListHeader title={tx("Clients")} count={11} actions={<>
            <SegmentedControl label={tx("Clients")} value="All" onValueChange={() => undefined} size="sm" options={[{ value: "All", label: tx("All") }, { value: "UAT", label: "UAT" }, { value: "Live", label: tx("Live") }]} />
            <div className="flex h-8 w-[220px] items-center gap-2 rounded-md border border-line-panel bg-surface px-2.5 text-[13.5px] text-t3">{tx("Search clients")}<span className="ms-auto"><Kbd>/</Kbd></span></div>
            <Button><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add client")}</Button></>} /></div>
        <div className="border-t border-line pt-[26px]"><Caption>{tx("Detail page (the client hub uses this)")}</Caption>
          <DetailHeader crumbs={[{ label: tx("Clients") }, { label: "Bluebird Tutors" }]} avatar="BT" title="Bluebird Tutors"
            meta={<><StatusBadge tone="blue" dot>UAT</StatusBadge><StatusBadge tone="ok" dot>{tx("Healthy")}</StatusBadge><Mono className="text-[12px] text-t3">v1.3.1</Mono><span className="text-t3">·</span><span className="text-[12.5px] text-t3">{tx("since 2 Dec")}</span></>}
            actions={<><Button variant="secondary"><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx("Open platform")}</Button><Button>{tx("Next step: add brand")}</Button></>}
            tabs={<UnderlineTabs value="Overview"><UnderlineTabsList>
              {([["Overview", undefined], ["Platform", undefined], ["Brand", undefined], ["Money", 3], ["People & support", undefined], ["Activity", undefined]] as const).map(([name, count]) => <UnderlineTab key={name} value={name} count={count}>{tx(name)}</UnderlineTab>)}
            </UnderlineTabsList></UnderlineTabs>} /></div>
      </BoardSection>

      <BoardSection title={tx("How it fits together")} note={tx("The Today layout again, rebuilt from the new parts only: sidebar, panel, header, stat strip, row.")}>
        <div dir="ltr" className="flex h-[560px] overflow-hidden rounded-[14px] border border-line bg-canvas">
          <SidebarFrame height={560} tx={tx} flat />
          <div className="m-2 ms-0 box-border flex min-w-0 flex-1 flex-col gap-[26px] rounded-[14px] border border-line-panel bg-surface px-11 py-9" dir={useDirOfBoard()}>
            {todayHeader}
            <KpiStrip items={[
              { label: tx("Follow-ups due"), value: "5", subline: tx("2 overdue"), tone: "danger" },
              { label: tx("Overdue invoices"), value: tx("EGP 37,700"), subline: tx("9 invoices · 2 clients") },
              { label: tx("Critical alerts"), value: "2", subline: tx("Backup · Telegram"), tone: "danger" },
              { label: tx("Fleet"), value: "7 / 7", subline: tx("All responding"), tone: "success" },
            ]} />
            <div className="flex flex-col gap-0.5">
              <ListRow selected time="11:16" status="danger" tag={tx("Follow-up")} title={tx("Call back about the offer")} actions={<Button>{tx("Call")}<Kbd className="bg-surface">C</Kbd></Button>} />
              <ListRow time="08:02" status="danger" tag={tx("Alert")} title={tx("Nightly backup failed on demo-staging-1")} actions={<Button variant="secondary">{tx("Open")}</Button>} />
              <ListRow time="—" status="warning" tag={tx("Money")} title={tx("EGP 31,500 overdue more than 90 days")} actions={<Button variant="secondary">{tx("Send reminder")}</Button>} />
            </div>
          </div>
        </div>
      </BoardSection>
    </Board>
  );
}

function useDirOfBoard(): "ltr" | "rtl" {
  const { language } = usePreferences();
  return language === "ar" ? "rtl" : "ltr";
}
void (null as unknown as ReactNode);
