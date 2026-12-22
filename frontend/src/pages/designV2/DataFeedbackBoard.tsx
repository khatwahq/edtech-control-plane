import type { ReactNode } from "react";
import { ArrowDownUp, Check, MoreHorizontal, Plus, Search, Undo2, Users, X } from "lucide-react";

import { Dot } from "@/components/ds/Dot";
import { FleetSquares } from "@/components/ds/FleetSquares";
import { Kbd } from "@/components/ds/Kbd";
import { SegmentedProgress } from "@/components/ds/SegmentedProgress";
import { Button } from "@/components/ui/button";
import { FormField, TextControl } from "@/components/ui/form-field";
import { PanelToast } from "@/components/ui/panel-toast";
import { StatusBadge } from "@/components/ui/status-badge";
import { usePreferences, useT } from "@/i18n";
import { cn } from "@/lib/utils";

import { Board, BoardSection, Caption, Mono } from "./Board";
import { useBoardText } from "./useBoardText";

const ROW_GRID = "grid grid-cols-[minmax(0,2.1fr)_90px_120px_90px_130px_minmax(0,1.6fr)_60px] gap-x-4";

type Row = { initials: string; name: string; stage: "UAT" | "Live"; health: "success" | "danger" | "warning"; healthWord: string; version: string; balance: string; late?: boolean; next: string; selected?: boolean; focus?: boolean };

/** An amount of money: "EGP 12,000" in English; in Arabic the number stays mono and Latin, with the unit ج.م after it in the sans face. */
function Money({ amount, num, unit, className }: { amount: string; num: string; unit: string; className?: string }) {
  const { language } = useT();
  if (language !== "ar") return <Mono className={cn(num, className)}>{`EGP ${amount}`}</Mono>;
  return <span className={cn("inline-flex items-baseline gap-[5px] whitespace-nowrap", className)}><Mono className={num}>{amount}</Mono><span className={unit}>ج.م</span></span>;
}

/** The "Data and feedback" board of the Panel v2 design system (DS-5): tables, charts, empty states, toasts and dialogs. */
export function DataFeedbackBoard() {
  const tx = useBoardText();
  const { theme } = usePreferences();
  const rows: Row[] = [
    { initials: "BT", name: "Bluebird Tutors", stage: "UAT", health: "success", healthWord: "Healthy", version: "v1.3.1", balance: "0", next: "Waiting on Brand · step 10 of 11" },
    { initials: "SC", name: "Sample Client 01", stage: "Live", health: "danger", healthWord: "Critical", version: "v1.3.1", balance: "31,500", late: true, next: "Send reminder · 7 invoices late", selected: true },
    { initials: "SC", name: "Sample Client 03", stage: "UAT", health: "warning", healthWord: "Attention", version: "v1.3.0", balance: "6,200", next: "Update to v1.3.1" },
    { initials: "SA", name: "Sample Academy 07", stage: "Live", health: "success", healthWord: "Healthy", version: "v1.3.1", balance: "0", next: "—", focus: true },
    { initials: "SC", name: "Sample Client 09", stage: "UAT", health: "success", healthWord: "Healthy", version: "v1.3.1", balance: "12,000", next: "Collect first payment" },
  ];
  const heading = (label: string, end?: boolean, current?: boolean) => (
    <div className={cn("flex items-center gap-[5px] text-[12px] font-medium", end ? "justify-end" : "justify-start", current ? "text-t2" : "text-t3")}>
      {tx(label)}{current && <ArrowDownUp aria-hidden="true" strokeWidth={1.75} className="size-3 text-t3" />}
    </div>
  );
  const months: [string, number, boolean?][] = [["Jul", 18000], ["Aug", 26000], ["Sep", 22000], ["Oct", 34000], ["Nov", 29000], ["Dec", 41000, true]];
  const ageRows: [string, number, string, boolean?][] = [["0 to 30 days", 62, "14,200"], ["31 to 60", 30, "6,000"], ["61 to 90", 14, "2,800"], ["90+ days", 41, "14,700", true]];
  const stat = (label: string, value: string, note: string, noteClass = "text-t3", money = false) => (
    <div>
      <div className="text-[12.5px] font-medium text-t3">{tx(label)}</div>
      <div className="mt-1.5 flex items-baseline gap-2.5">
        {money ? <Money amount={value} num="text-[26px] tracking-[-0.03em] font-sans" unit="text-[24px]" className="font-semibold text-t1" /> : <Mono className="font-sans text-[26px] font-semibold tracking-[-0.03em] text-t1">{value}</Mono>}
        <span className={cn("text-[12.5px]", noteClass)}>{tx(note)}</span>
      </div>
    </div>
  );
  const emptyBox = (icon: ReactNode, title: string, text: string, actions?: ReactNode) => (
    <div className="flex min-h-[275px] flex-col items-center justify-center gap-3.5 rounded-xl border border-dashed border-line-panel px-6 py-8 text-center">
      <span className="flex size-10 items-center justify-center rounded-[10px] bg-soft text-t3">{icon}</span>
      <div>
        <div className="text-[14.5px] font-semibold text-t1">{tx(title)}</div>
        <div className="mx-auto mt-1.5 max-w-[300px] text-[12.5px] leading-[1.65] text-t3">{tx(text)}</div>
      </div>
      <div className="flex flex-wrap items-center gap-2">{actions}</div>
    </div>
  );
  const dialogFrame = (label: string, children: ReactNode) => (
    <div className="flex justify-center rounded-xl border border-line bg-(--scrim) px-6 py-9">
      <div role="dialog" aria-label={label} className="box-border flex w-full max-w-[420px] flex-col gap-3.5 rounded-[14px] border border-line-panel bg-surface px-[22px] pb-[18px] pt-[22px] shadow-float">{children}</div>
    </div>
  );
  const dialogHead = (title: string) => (
    <div className="flex items-start gap-3">
      <h3 className="m-0 flex-1 text-[16px] font-semibold leading-[1.45] tracking-[-0.015em] text-t1">{tx(title)}</h3>
      <Button variant="ghost" size="icon" className="size-6" aria-label={tx("Close")}><X aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
    </div>
  );
  const iconSvg = "size-5";
  return (
    <Board eyebrow={tx("KHATWA CONTROL · DESIGN SYSTEM · BRAND V1")} title={tx("Data and feedback")} subtitle={tx("Tables, charts, empty states, toasts and dialogs.")}
      badge={tx(theme === "dark" ? "English · Dark" : "English · Light")}>
      <BoardSection first title={tx("Tables")} note={tx("The panel is mostly tables, so they are the calmest thing on the page: hairline under the header, rounded rows, status as a dot plus a word.")}>
        <div className="rounded-xl border border-line px-1.5 pt-1.5">
          <div className={cn(ROW_GRID, "border-b border-line px-4 py-2.5")}>
            {heading("Client")}{heading("Stage")}{heading("Health")}{heading("Version")}{heading("Balance", true, true)}{heading("Next action")}<div />
          </div>
          <div className="flex flex-col gap-0.5 pt-1">
            {rows.map((row, index) => (
              <div key={index} className={cn(ROW_GRID, "h-12 items-center rounded-[10px] px-4", row.selected && "bg-blue-tint", row.focus && "shadow-[inset_0_0_0_2px_var(--color-primary)]")}>
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="flex size-[26px] items-center justify-center rounded-full bg-track text-[10.5px] font-semibold text-t2">{row.initials}</span>
                  <span className="truncate text-[14px] font-medium text-t1">{row.name}</span>
                </div>
                <div><StatusBadge tone={row.stage === "UAT" ? "blue" : "ok"}>{row.stage === "UAT" ? "UAT" : tx("Live")}</StatusBadge></div>
                <div className="flex items-center gap-[7px] text-[12.5px] text-t2"><Dot status={row.health} />{tx(row.healthWord)}</div>
                <div><Mono className="text-[12px] text-t3">{row.version}</Mono></div>
                <div className="text-end"><Money amount={row.balance} num="text-[13px]" unit="text-[11px]" className={cn("font-medium", row.late ? "text-bad" : "text-t1")} /></div>
                <div className="truncate text-[12.5px] text-t3">{tx(row.next)}</div>
                <div className="flex justify-end"><Button variant="ghost" size="icon" className="size-6" aria-label={tx("More")}><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5 text-t3" /></Button></div>
              </div>
            ))}
          </div>
          <div className="mt-1.5 flex h-[45px] items-center gap-3 border-t border-line px-4 text-[12.5px] text-t3">
            <span>{tx("5 of 11 clients")}</span>
            <span className="ms-auto inline-flex items-center gap-1.5"><Kbd>J</Kbd><Kbd>K</Kbd><span>{tx("to move")}</span><Kbd>↵</Kbd><span>{tx("to open")}</span></span>
          </div>
        </div>
        <div className="flex flex-wrap gap-[26px] text-[12px] text-t3">
          <span className="inline-flex items-center gap-2"><span className="h-3 w-4 rounded-[4px] border border-blue-tint-edge bg-blue-tint" />{tx("Selected row")}</span>
          <span className="inline-flex items-center gap-2"><span className="h-3 w-4 rounded-[4px] shadow-[inset_0_0_0_2px_var(--color-primary)]" />{tx("Keyboard focus")}</span>
          <span className="inline-flex items-center gap-2"><Mono className="text-[12px] text-t1">1,234</Mono><span>{tx("Money and counts: mono, aligned to the end")}</span></span>
          <span>{tx("Row height 48. No zebra stripes, no cell borders.")}</span>
        </div>
      </BoardSection>

      <BoardSection title={tx("Charts")} note={tx("Small, flat, honest. A chart answers one question and the number is written next to it.")}>
        <div className="grid grid-cols-3 items-start gap-10">
          <div className="flex flex-col gap-3.5">
            {stat("Collected per month", "41,000", "+41% vs Nov", "text-positive", true)}
            <div role="img" aria-label={tx("Bar chart, collected per month, July to December")} dir="ltr" className="relative h-[178px]">
              {[60, 92, 124, 156].map((bottom) => <div key={bottom} style={{ bottom }} className="absolute inset-x-0 border-t border-dashed border-line" />)}
              <div className="absolute inset-[0_0_22px_0] flex items-end gap-2.5">
                {months.map(([month, value, current]) => (
                  <div key={month} className="flex h-full flex-1 flex-col items-center justify-end gap-1.5">
                    <Mono className={cn("text-[11px]", current ? "font-medium text-t1" : "text-t3")}>{value.toLocaleString("en-US")}</Mono>
                    <div style={{ height: value * 0.0032 }} className={cn("w-full max-w-[34px] rounded-[5px_5px_2px_2px]", current ? "bg-primary" : "bg-bar")} />
                  </div>
                ))}
              </div>
              <div className="absolute inset-x-0 bottom-0 flex">{months.map(([month]) => <div key={month} className="flex-1 text-center text-[11.5px] text-t3">{tx(month)}</div>)}</div>
            </div>
          </div>
          <div className="flex flex-col gap-3.5">
            {stat("Uptime, last 30 days", "99.94%", "7 servers")}
            <svg role="img" aria-label={tx("Line chart, uptime trending up")} width="100%" viewBox="0 0 280 60" preserveAspectRatio="none" className="h-[118px] overflow-visible" style={{ direction: "ltr" }}>
              <path d="M0,48 L40,38 L80,44 L120,26 L160,32 L200,14 L240,20 L280,8 L280,60 L0,60Z" className="fill-primary" opacity="0.12" />
              <path d="M0,48 L40,38 L80,44 L120,26 L160,32 L200,14 L240,20 L280,8" fill="none" className="stroke-primary" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
              <circle cx="280" cy="8" r="3.5" className="fill-primary" />
            </svg>
            <div dir="ltr" className="flex justify-between"><Mono className="text-[11px] text-t3">30d</Mono><Mono className="text-[11px] text-t3">0</Mono></div>
          </div>
          <div className="flex flex-col gap-3.5">
            {stat("Overdue by age", "37,700", "9 invoices", "text-t3", true)}
            <div className="flex flex-col gap-3.5 pt-1">
              {ageRows.map(([label, width, amount, late]) => (
                <div key={label} className="grid grid-cols-[90px_minmax(0,1fr)_92px] items-center gap-3">
                  <span className="text-[12.5px] text-t2">{tx(label)}</span>
                  <span className="h-2.5 rounded-[3px] bg-soft"><span style={{ width: `${width}%` }} className={cn("block h-2.5 rounded-[3px]", late ? "bg-bad" : "bg-primary")} /></span>
                  <span className="text-end"><Money amount={amount} num="text-[12px]" unit="text-[11px]" className={late ? "font-medium text-t1" : "text-t3"} /></span>
                </div>
              ))}
            </div>
          </div>
        </div>
        <div className="border-t border-line pt-[26px]">
          <div className="grid grid-cols-3 items-start gap-10">
            <div className="min-w-0">
              <Caption>{tx("Step progress")}</Caption>
              <div className="flex flex-col gap-4">
                {([["Bluebird Tutors", 10], ["Sample Client 03", 1]] as const).map(([name, done]) => (
                  <div key={name}>
                    <div className="flex justify-between text-[13px]"><span className="font-medium text-t1">{name}</span><Mono className="text-[12px] text-t3">{done}/11</Mono></div>
                    <SegmentedProgress className="mt-2" value={done} total={11} label={name} />
                  </div>
                ))}
              </div>
            </div>
            <div className="min-w-0">
              <Caption>{tx("Status squares")}</Caption>
              <div className="flex flex-col gap-2.5">
                <div className="flex justify-between"><span className="text-[13px] font-semibold text-t1">{tx("Fleet")}</span><span className="text-[12.5px] text-positive">{tx("7 / 7 up")}</span></div>
                <FleetSquares statusLabel={(status) => status} servers={[1, 2, 3, 4, 5, 6].map((n) => ({ id: String(n), name: `server-${n}`, status: "success" as const })).concat([{ id: "7", name: "server-7", status: "neutral" as never }])} />
                <span className="text-[12px] text-t3">{tx("Grey: not probed from outside.")}</span>
              </div>
            </div>
            <p className="m-0 text-[12.5px] leading-[1.7] text-t3">{tx("One series is Electric Blue, the rest are neutral. Red appears only for what is actually late. Direct labels on the bars, no legend boxes, no gridline clutter. Charts keep time left to right in Arabic too.")}</p>
          </div>
        </div>
      </BoardSection>

      <BoardSection title={tx("Empty states")} note={tx("Always say what this place is for and give the next step. Three kinds: nothing yet, nothing found, nothing left to do.")}>
        <div className="grid grid-cols-3 items-start gap-5">
          {emptyBox(<Users aria-hidden="true" strokeWidth={1.75} className={iconSvg} />, "No clients yet", "A lead becomes a client in one click. Your first one will show up here.",
            <><Button><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add a lead")}</Button><Button variant="secondary">{tx("Import")}</Button></>)}
          {emptyBox(<Search aria-hidden="true" strokeWidth={1.75} className={iconSvg} />, "Nothing matches", "No client matches “bluebird”. Check the spelling or clear the filter.", <Button variant="secondary">{tx("Clear filter")}</Button>)}
          {emptyBox(<Check aria-hidden="true" strokeWidth={1.75} className={iconSvg} />, "You are all caught up", "Nothing needs you right now. New follow-ups and alerts will appear here.")}
        </div>
      </BoardSection>

      <BoardSection title={tx("Toasts")} note={tx("Bottom corner, stacked upward. Good news leaves after 6 seconds; errors and due-now stay. Every toast that changes data offers Undo.")}>
        <div className="grid grid-cols-2 items-start gap-6">
          <PanelToast status="success" closeLabel={tx("Close")} title={tx("Payment applied")} detail={tx("EGP 12,000 went to the 2 oldest invoices of Sample Client 01.")}
            actions={<><Button variant="secondary" size="compact"><Undo2 aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Undo")}</Button><Button variant="ghost" size="compact">{tx("View")}</Button></>} />
          <PanelToast status="danger" closeLabel={tx("Close")} title={tx("Could not reach demo-staging-1")} detail={tx("The check timed out. Errors stay until you close them.")}
            actions={<><Button size="compact">{tx("Try again")}</Button><Button variant="ghost" size="compact">{tx("Details")}</Button></>} />
          <PanelToast status="danger" closeLabel={tx("Close")} title={tx("Due now · 11:16")} detail={tx("Call back about the offer · Sample Prospect 04")}
            actions={<><Button size="compact">{tx("Done")}</Button><Button variant="secondary" size="compact">{tx("Snooze 1 h")}</Button><Button variant="secondary" size="compact">{tx("Open lead")}</Button></>} />
          <PanelToast status="info" closeLabel={tx("Close")} title={tx("Preparing demo-staging-1")} detail={tx("Step 3 of 5 · installing the base system")}
            progress={<SegmentedProgress value={3} total={5} label={tx("Preparing demo-staging-1")} />} />
        </div>
      </BoardSection>

      <BoardSection title={tx("Dialogs")} note={tx("Small and quiet. Cancel is a ghost button on the start side, the action on the end side, and in Arabic both mirror. Destructive actions need the name typed.")}>
        <div className="grid grid-cols-2 items-start gap-6">
          {dialogFrame(tx("Convert Sample Prospect 04 to a client?"), (
            <>
              {dialogHead("Convert Sample Prospect 04 to a client?")}
              <p className="m-0 text-[13.5px] leading-[1.7] text-t2">{tx("Its history stays. A client page opens at the UAT stage.")}</p>
              <div className="flex justify-end gap-2 pt-1.5"><Button variant="ghost">{tx("Cancel")}</Button><Button>{tx("Convert")}</Button></div>
            </>
          ))}
          {dialogFrame(tx("Abandon this Prepare run?"), (
            <>
              {dialogHead("Abandon this Prepare run?")}
              <p className="m-0 text-[13.5px] leading-[1.7] text-t2">{tx("The server stays as it is and you can start again later. Type its name to confirm.")}</p>
              <FormField label={tx("Server name")}><TextControl mono defaultValue="demo-stag" className="border-primary shadow-field-focus" /></FormField>
              <div className="flex justify-end gap-2 pt-1.5"><Button variant="ghost">{tx("Cancel")}</Button><Button variant="dangerConfirm" disabled>{tx("Abandon")}</Button></div>
            </>
          ))}
        </div>
      </BoardSection>
    </Board>
  );
}
