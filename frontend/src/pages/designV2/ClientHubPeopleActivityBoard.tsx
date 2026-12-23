import type { ReactNode } from "react";
import { ArrowRight, Bell, Check, ChevronRight, Info, Landmark, MoreHorizontal, Pencil, Phone, Plus, Server, TriangleAlert, Users } from "lucide-react";

import { Button } from "@/components/ui/button";
import { TextControl } from "@/components/ui/form-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";

import { Mono, Money } from "./Board";
import { Card, HubScreen, type Tx } from "./ClientHubBoard";
import { useBoardText } from "./useBoardText";

const noop = () => undefined;

/** A short date or time with a Latin number: mono in English, natural order in Arabic (so "4 ديسمبر" is not forced left to right). */
const when = (text: string, className = "text-[12px]") => <span className={cn("whitespace-nowrap font-mono tabular-nums text-t3 ar:font-sans", className)}>{text}</span>;

/** The People and support tab (screen 16): who is on the platform, the support inbox and a way to reach the owner. */
export function PeopleSupportScreen({ tx }: { tx: Tx }) {
  const COLS = "grid grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_150px_120px_40px] gap-x-4";
  const people: [string, string, string, string, string][] = [
    ["SO", "Sample Owner 01", "Owner", "+20 100 000 0000", "Today 09:12"],
    ["SM", "Sample Manager 02", "Admin on the platform", "+20 100 000 0001", "Yesterday"],
    ["ST", "Sample Teacher 03", "Teacher", "+20 100 000 0002", "12 Dec"],
  ];
  const tickets: [string, string, ReactNode, string][] = [
    ["Students cannot see a lesson video", "Sample ticket 118", <StatusBadge key="a" tone="warn" dot>{tx("Open · state")}</StatusBadge>, "2 h ago"],
    ["How do I add a teacher?", "Sample ticket 109", <StatusBadge key="b" tone="ok" dot>{tx("Solved")}</StatusBadge>, "11 Dec"],
  ];
  return (
    <HubScreen tx={tx} height={700} tab="People & support">
      <div className="grid grid-cols-[minmax(0,1fr)_340px] items-start gap-6">
        <div className="flex min-w-0 flex-col gap-5">
          <Card title={tx("People on the platform")} action={<Button variant="secondary" size="compact"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add person")}</Button>}>
            <div className="rounded-xl border border-line px-1.5 pb-2 pt-1.5">
              <div className={cn(COLS, "border-b border-line px-4 py-2.5 text-[12px] font-medium text-t3 ar:text-[12.5px]")}>
                <div>{tx("Person")}</div><div>{tx("Role")}</div><div>{tx("WhatsApp")}</div><div>{tx("Last seen")}</div><span />
              </div>
              <div className="flex flex-col gap-0.5 pt-1">
                {people.map(([initials, name, role, phone, seen]) => (
                  <div key={name} className={cn(COLS, "min-h-[50px] items-center rounded-[10px] px-4")}>
                    <div className="flex items-center gap-2.5">
                      <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-track text-[11px] font-semibold text-t2">{initials}</span>
                      <span className="text-[13.5px] font-medium text-t1">{name}</span>
                    </div>
                    <span className="text-[13.5px] text-t2">{tx(role)}</span>
                    <Mono className="text-[12px] text-t3">{phone}</Mono>
                    {when(tx(seen))}
                    <div className="flex justify-end"><Button variant="ghost" size="icon" aria-label="Actions" className="size-6 text-t3"><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button></div>
                  </div>
                ))}
              </div>
            </div>
          </Card>
        </div>
        <div className="flex flex-col gap-5">
          <Card title={tx("Support")} action={<Button variant="secondary" size="compact"><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx("Open support inbox")}</Button>}>
            <div className="flex flex-col">
              {tickets.map(([title, id, badge, time], index) => (
                <div key={id} className={cn("flex min-h-11 items-center gap-3", index > 0 && "mt-1.5 border-t border-line pt-[11px]")}>
                  <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-[9px]", index === 0 ? "bg-warn-tint" : "bg-soft")}><Bell aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5", index === 0 ? "text-warn-text" : "text-t2")} /></span>
                  <div className="flex min-w-0 flex-col gap-[3px]"><span className="text-[13.5px] font-medium text-t1">{tx(title)}</span><Mono className="text-[11.5px] text-t3">{id}</Mono></div>
                  <span className="ms-auto flex items-center gap-2.5">{badge}{when(tx(time))}</span>
                </div>
              ))}
            </div>
          </Card>
          <Card title={tx("Contact the owner")}>
            <div className="flex flex-col gap-2.5">
              <Button variant="secondary" className="w-full justify-center"><Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Message on WhatsApp")}</Button>
              <Button variant="ghost" className="w-full justify-center"><Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Call · rule")}</Button>
              <span className="text-[12px] leading-[1.6] text-t3 ar:text-[12.5px]">{tx("Replies come back to the Support inbox.")}</span>
            </div>
          </Card>
        </div>
      </div>
    </HubScreen>
  );
}

const TONE = {
  blue: ["bg-blue-tint", "text-primary-text"],
  warn: ["bg-warn-tint", "text-warn-text"],
  ok: ["bg-ok-tint", "text-ok-text"],
  bad: ["bg-bad-tint", "text-bad"],
  soft: ["bg-soft", "text-t2"],
} as const;

/** The Business and Changes switch at the top of the Activity tab. */
function ViewSwitch({ tx, view, hint }: { tx: Tx; view: "business" | "changes"; hint: string }) {
  return (
    <div className="flex items-center gap-3">
      <SegmentedControl label={tx("Activity view")} value={view} onValueChange={noop} options={[{ value: "business", label: tx("Business · section") }, { value: "changes", label: tx("Changes") }]} />
      <span className="text-[12.5px] text-t3 ar:text-[13px]">{tx(hint)}</span>
    </div>
  );
}

/** The Activity tab, Changes view (screen 18): everything that changed for this client, by day. */
export function ActivityScreen({ tx }: { tx: Tx }) {
  const groups: [string, [typeof Phone, keyof typeof TONE, string, string, string][]][] = [
    ["Today · section", [
      [Phone, "blue", "Brand files requested from the owner", "Moataz", "09:12"],
      [Bell, "warn", "Support ticket opened: lesson video", "Sample Owner 01", "07:40"],
    ]],
    ["Yesterday", [
      [Pencil, "ok", "bluebird-staging-1 deployed v1.3.1", "Moataz", "16:05"],
      [TriangleAlert, "bad", "Invoice INV-0021 became overdue", "System", "00:00"],
    ]],
    ["Earlier", [
      [Landmark, "ok", "First payment recorded · EGP 30,000", "Moataz", "4 Dec"],
      [Server, "soft", "Server created · bluebird-staging-1", "Moataz", "3 Dec"],
      [Users, "soft", "Lead converted to client", "Moataz", "2 Dec"],
    ]],
  ];
  return (
    <HubScreen tx={tx} height={848} tab="Activity">
      <div className="flex flex-col gap-6">
        <ViewSwitch tx={tx} view="changes" hint="Everything that changed for this client." />
        <div className="flex items-center gap-2">
          <SegmentedControl label={tx("Filter")} value="all" onValueChange={noop} options={[{ value: "all", label: tx("All") }, { value: "money", label: tx("Money") }, { value: "platform", label: tx("Platform") }, { value: "people", label: tx("People") }]} />
          <span className="ms-auto"><TextControl className="w-[260px]" aria-label={tx("Search activity")} placeholder={tx("Search activity")} /></span>
        </div>
        {groups.map(([day, rows]) => (
          <div key={day} className="flex flex-col">
            <div className="py-1.5 text-[12px] font-medium text-t3 ar:text-[12.5px]">{tx(day)}</div>
            <div className="rounded-xl border border-line px-4">
              {rows.map(([Icon, tone, text, who, time], index) => (
                <div key={text} className={cn("flex min-h-11 items-center gap-3", index > 0 && "border-t border-line")}>
                  <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-[9px]", TONE[tone][0])}><Icon aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5", TONE[tone][1])} /></span>
                  <div className="flex flex-col gap-0.5"><span className="text-[13.5px] font-medium text-t1">{tx(text)}</span><span className="text-[12px] text-t3">{who === "System" ? tx(who) : who}</span></div>
                  <span className="ms-auto flex items-center gap-2.5">{when(tx(time), "text-[11.5px]")}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </HubScreen>
  );
}

const SERIES: { title: string; axis: [string, string, string]; bars: number[] }[] = [
  { title: "Orders", axis: ["0", "5", "10"], bars: [90, 40, 60, 60, 60, 50, 50, 40, 10, 70, 90, 80, 70, 60, 50, 30, 40, 40, 80, 90, 80, 70, 40, 50, 50, 50, 40, 40, 40, 40] },
  { title: "New registrations", axis: ["0", "5", "10"], bars: [60, 30, 40, 50, 100, 90, 80, 80, 40, 50, 60, 60, 50, 40, 90, 50, 70, 80, 70, 60, 60, 50, 30, 80, 90, 90, 80, 70, 30, 40] },
  { title: "Active students (30 days)", axis: ["0", "700", "1,400"], bars: [82.9, 82.1, 81.8, 81.4, 81.1, 86.8, 86.6, 86.3, 85.7, 85.1, 84.7, 84.3, 84, 83.6, 89.3, 88.9, 88.6, 88.2, 87.7, 87.3, 86.9, 86.4, 86.1, 85.7, 91.8, 91.4, 91.1, 90.7, 90.4, 90] },
  { title: "Watch hours", axis: ["0", "100", "200"], bars: [71, 37, 50.5, 59, 55.5, 62, 88.5, 84, 43.5, 60, 71, 67.5, 63.5, 59, 60, 51.5, 71, 85, 80, 76, 71.5, 67.5, 35, 47.5, 66.5, 94, 90, 85, 37.5, 40] },
];

/** One bar chart card of the history: a tick column, hairline guides and 30 bars. */
function BarCard({ tx, title, axis, bars }: { tx: Tx; title: string; axis: [string, string, string]; bars: number[] }) {
  const dates = ["19 Nov", "26 Nov", "3 Dec", "10 Dec", "17 Dec"];
  return (
    <Card title={tx(title)}>
      <div className="flex gap-2.5">
        <div className="relative h-[150px] w-[38px] shrink-0">
          {axis.map((tick, i) => <span key={tick} style={{ bottom: `${i * 50}%` }} className="absolute inset-x-0 flex h-0 items-center justify-end"><Mono className="text-[11px] text-t3">{tick}</Mono></span>)}
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <div className="relative h-[150px]">
            {[0, 50, 100].map((at) => <span key={at} style={{ bottom: `${at}%` }} className="absolute inset-x-0 h-px bg-line" />)}
            <div className="absolute inset-0 flex items-end gap-[3px]">
              {bars.map((h, i) => <span key={i} style={{ height: `${h}%` }} className="flex-1 rounded-t-[3px] bg-primary" />)}
            </div>
          </div>
          <div className="flex justify-between">{dates.map((d) => <span key={d} className="text-[11px] text-t3">{tx(d)}</span>)}</div>
        </div>
      </div>
    </Card>
  );
}

/** The Activity tab, Business view (screen 47): yesterday's counts and totals, then 30-day history. Never student names. */
export function ActivityBusinessScreen({ tx }: { tx: Tx }) {
  const big = (n: string) => <Mono className="text-[28px] font-semibold leading-[1.1] tracking-[-0.03em] text-t1 font-sans">{n}</Mono>;
  const tile = (label: string, value: string, sub?: ReactNode) => (
    <div key={label} className="flex min-w-0 flex-col gap-1.5 rounded-xl border border-line px-[18px] py-4">
      <span className="text-[12.5px] font-medium text-t3 ar:text-[13px]">{tx(label)}</span>
      {big(value)}
      {sub && <span className="text-[12px] text-t3 ar:text-[12.5px]">{sub}</span>}
    </div>
  );
  return (
    <HubScreen tx={tx} height={1357} tab="Activity" actions={<></>}>
      <div className="flex flex-col gap-6">
        <ViewSwitch tx={tx} view="business" hint="How the client business is doing. Counts and totals only, never student names." />
        <div className="flex flex-col gap-[5px]">
          <span className="text-[19px] font-semibold text-t1">{tx("Yesterday")} · <span className="font-mono text-[15px] font-normal text-t2 ar:font-sans">{tx("17 Dec")}</span></span>
          <span className="flex items-center gap-2 text-[12.5px] text-t3 ar:text-[13px]">
            <StatusBadge tone="ok" dot><Check aria-hidden="true" strokeWidth={2} className="size-3" />{tx("Reporting normally")}</StatusBadge>{tx("Updated today at 06:00")}
          </span>
        </div>
        <div className="grid grid-cols-3 gap-4">
          {tile("Orders", "4", (
            <span className="flex flex-col gap-[3px]">
              <span><Money amount="1,108.58" num="text-[13px] font-medium text-t2" unit="text-[11px] font-medium text-t2" /> {tx("earned")}</span>
              <span><Mono className="text-[12px] text-t3">USD 18.75</Mono> {tx("earned")}</span>
            </span>
          ))}
          {tile("New registrations", "3")}
          {tile("Active students", "735", tx("1,260 in the last 30 days"))}
          {tile("Total students", "2,290")}
          {tile("Exam attempts", "27")}
          {tile("Watch hours", "74.8")}
        </div>
        <div className="flex items-start gap-2.5 rounded-[10px] bg-soft px-3.5 py-3 text-[12.5px] leading-[1.65] text-t2 ar:text-[13px]"><Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0 text-t3" /><span>{tx("No exchange rate is applied. The main figure is in EGP and other currencies show below it as their own amounts. To confirm: the rate source, if a combined total is ever wanted.")}</span></div>
        <div className="flex items-center gap-2.5 rounded-xl border border-line px-4 py-3">
          <ChevronRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 text-t3 rtl:rotate-180" />
          <span className="text-[13.5px] font-medium text-t2">{tx("More numbers")}</span>
          <span className="ms-auto text-[12px] text-t3 ar:text-[12.5px]">{tx("Student actions, answers inside videos, and their charts")}</span>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-[17px] font-semibold text-t1">{tx("History")}</span>
          <span className="ms-auto"><SegmentedControl label={tx("Period")} value="30" onValueChange={noop} options={[{ value: "30", label: tx("30 days") }, { value: "365", label: tx("12 months") }]} /></span>
        </div>
        <div className="grid grid-cols-2 gap-4">{SERIES.map((s) => <BarCard key={s.title} tx={tx} {...s} />)}</div>
      </div>
    </HubScreen>
  );
}

/** The People and support, Activity and Activity (business numbers) tab boards, one under the other. */
export function ClientHubPeopleActivityBoard() {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-10 bg-canvas">
      <PeopleSupportScreen tx={tx} />
      <ActivityScreen tx={tx} />
      <ActivityBusinessScreen tx={tx} />
    </div>
  );
}
