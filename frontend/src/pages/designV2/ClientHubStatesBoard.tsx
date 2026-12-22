import type { ReactNode } from "react";
import { ChevronRight, Check, LoaderCircle, Plus, RotateCw, TriangleAlert } from "lucide-react";

import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { SearchableSelect } from "@/components/ui/searchable-select";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";

import { Money, Mono } from "./Board";
import { Card, HubScreen, Row, Stat, type Tx } from "./ClientHubBoard";
import { useBoardText } from "./useBoardText";

const UAT_ONLY = <StatusBadge tone="blue" dot>UAT</StatusBadge>;
const NO_ACTIONS = <></>;

/** The Brand and look tab, Interface view (screen 32): the platform switches, the defaults and what Apply does. */
export function InterfaceScreen({ tx }: { tx: Tx }) {
  const toggles: [string, string, boolean][] = [
    ["New dashboard v2", "The redesigned student and admin dashboard", true],
    ["New student app screens", "Lessons and quizzes", false],
    ["Show Powered by Khatwa", "Signature in the platform footer", true],
    ["Maintenance banner", "Tells students a short pause is coming", false],
  ];
  const after = (badge: ReactNode, text: string, first?: boolean) => (
    <div className={cn("flex min-h-11 items-center gap-3", !first && "border-t border-line")}>{badge}<span className="ms-auto text-end text-[12px] text-t3 ar:text-[12.5px]">{tx(text)}</span></div>
  );
  return (
    <HubScreen tx={tx} height={855} tab="Brand & look" actions={NO_ACTIONS}>
      <div className="mb-6 flex items-center gap-3">
        <SegmentedControl label={tx("Brand")} value="interface" onValueChange={() => undefined} options={[{ value: "brand", label: tx("Brand") }, { value: "interface", label: tx("Interface") }]} />
        <span className="text-[12.5px] text-t3 ar:text-[13px]">{tx("Logo and colours, plus how the student platform looks and starts.")}</span>
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)_340px] items-start gap-6">
        <div className="flex min-w-0 flex-col gap-5">
          <Card title={tx("Platform interface")}>
            <div className="flex flex-col gap-3.5">
              {toggles.map(([name, hint, on], index) => (
                <div key={name} className={cn("flex min-h-11 items-center gap-3", index > 0 && "border-t border-line")}>
                  <Switch checked={on} aria-label={tx(name)} />
                  <div className="flex flex-col gap-0.5"><span className="text-[13.5px] font-medium text-t1">{tx(name)}</span><span className="text-[12px] text-t3 ar:text-[12.5px]">{tx(hint)}</span></div>
                </div>
              ))}
            </div>
          </Card>
          <Card title={tx("Defaults")}>
            <div className="grid grid-cols-2 gap-4">
              <FormField label={tx("Default language")}><SearchableSelect label={tx("Default language")} value="ar" onValueChange={() => undefined} placeholder="" options={[{ value: "ar", label: tx("Arabic") }]} /></FormField>
              <FormField label={tx("Default theme")}><SearchableSelect label={tx("Default theme")} value="light" onValueChange={() => undefined} placeholder="" options={[{ value: "light", label: tx("Light") }]} /></FormField>
            </div>
          </Card>
          <div className="flex items-center gap-3 rounded-xl border border-line px-4 py-3.5">
            <StatusBadge tone="warn" dot>{tx("Changes not applied yet")}</StatusBadge>
            <span className="ms-auto flex gap-2"><Button variant="ghost">{tx("Discard")}</Button><Button>{tx("Apply")}</Button></span>
          </div>
        </div>
        <div className="flex flex-col gap-5">
          <Card title={tx("Good to know")}>
            <span className="text-[13px] leading-[1.7] text-t2 ar:text-[13.5px]">{tx("Changes reach the client when you press Apply. Turning New dashboard v2 off is safe at any time. The change is saved in Activity.")}</span>
          </Card>
          <Card title={tx("What you see after Apply")}>
            <div className="flex flex-col">
              {after(<StatusBadge tone="blue" dot>{tx("Applying…")}</StatusBadge>, "Takes a few seconds. You can leave the page.", true)}
              {after(<StatusBadge tone="ok" dot><Check aria-hidden="true" strokeWidth={2} className="size-[11px]" />{tx("Live on the server")}</StatusBadge>, "Students already see the change.")}
              {after(<StatusBadge tone="bad" dot>{tx("Could not apply")}</StatusBadge>, "Plain reason and a Try again button.")}
            </div>
            <div className="flex gap-2 pt-1"><Button variant="secondary" size="compact">{tx("Try again · rule")}</Button></div>
          </Card>
          <div className="flex items-center gap-2.5 rounded-xl border border-line px-4 py-3">
            <ChevronRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 text-t3 rtl:rotate-180" />
            <span className="text-[13.5px] font-medium text-t2">{tx("Technical details")}</span>
            <StatusBadge>{tx("Owners")}</StatusBadge>
            <span className="ms-auto text-[12px] text-t3 ar:text-[12.5px]">{tx("Settings file and version")}</span>
          </div>
        </div>
      </div>
    </HubScreen>
  );
}

/** A grey placeholder bar of a loading card. */
function Bar({ w, h, round }: { w: number | string; h: number; round?: boolean }) {
  return <span style={{ width: w, height: h }} className={cn("block shrink-0 bg-track", round ? "rounded-full" : "rounded-md")} />;
}

function SkeletonRows({ widths }: { widths: string[] }) {
  return <>{widths.map((w) => (
    <div key={w} className="flex min-h-9 items-center gap-3 border-t border-line"><Bar w={7} h={7} round /><Bar w={w} h={12} /></div>
  ))}</>;
}

/** One state frame: a tinted caption strip with the state badge, then the page in that state. */
function StateFrame({ badge, caption, children }: { badge: ReactNode; caption: string; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col rounded-[14px] border border-line">
      <div className="flex items-center gap-3 rounded-t-[14px] border-b border-line bg-soft px-[18px] py-3">{badge}<span className="text-[12.5px] text-t3 ar:text-[13px]">{caption}</span></div>
      <div className="flex min-w-0 flex-col gap-4 p-[18px]">{children}</div>
    </section>
  );
}

const STATE_GRID = "grid grid-cols-[minmax(0,1fr)_300px] items-start gap-5";

/** The Overview states (screen 43): loading, empty and one failed card. */
export function OverviewStatesScreen({ tx }: { tx: Tx }) {
  const dash = (n: string) => <Mono className="text-[26px] font-semibold tracking-[-0.03em] font-sans">{n}</Mono>;
  const money = (amount: string) => <Money amount={amount} num="font-sans" unit="text-[24px] font-semibold" />;
  const skeletonStat = (key: number) => (
    <div key={key} className="flex flex-1 flex-col gap-[9px] py-3.5"><Bar w={70} h={11} /><Bar w={90} h={24} /><Bar w={110} h={11} /></div>
  );
  const statStrip = (stats: ReactNode) => <div className="flex gap-7 border-y border-line">{stats}</div>;
  const divider = <span className="w-px bg-line" />;
  const plus = <Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />;
  return (
    <HubScreen tx={tx} height={1959} tab="Overview" meta={UAT_ONLY} actions={NO_ACTIONS}>
      <div className="flex flex-col gap-6">
        <StateFrame badge={<StatusBadge tone="blue" dot>{tx("Loading")}</StatusBadge>} caption={tx("Page header shows at once. Each card fills in as its data arrives.")}>
          <div className="flex items-center gap-2 text-[12.5px] text-t3 ar:text-[13px]"><LoaderCircle aria-hidden="true" strokeWidth={2.2} className="size-3.5 text-primary-text" />{tx("Loading Bluebird Tutors…")}</div>
          <div className={STATE_GRID}>
            <div className="flex flex-col gap-4">
              {statStrip([0, 1, 2, 3].flatMap((i) => (i === 0 ? [skeletonStat(i)] : [<span key={`d${i}`} className="w-px bg-line" />, skeletonStat(i)])))}
              <Card title={tx("Platform")}><SkeletonRows widths={["60%", "45%", "70%"]} /></Card>
              <Card title={tx("Recent activity")}><SkeletonRows widths={["60%", "45%", "70%", "52%"]} /></Card>
            </div>
            <div className="flex flex-col gap-4">
              <Card title={tx("Details")}><SkeletonRows widths={["60%", "45%", "70%", "52%"]} /></Card>
              <Card title={tx("People")}><SkeletonRows widths={["60%", "45%"]} /></Card>
            </div>
          </div>
        </StateFrame>
        <StateFrame badge={<StatusBadge dot>{tx("Empty · state")}</StatusBadge>} caption={tx("A client that was just converted from a lead. Every card says what is missing and offers the next step.")}>
          <div className={STATE_GRID}>
            <div className="flex flex-col gap-4">
              <section className="flex flex-col gap-2.5 rounded-xl border border-blue-tint-edge bg-blue-tint px-[18px] py-4">
                <div className="flex items-center gap-3">
                  <span className="text-[14.5px] font-semibold text-t1 ar:text-[15px]">{tx("Step 1 of 12 · Create the server")}</span>
                  <span className="ms-auto"><Button size="compact">{plus}{tx("Create server")}</Button></span>
                </div>
                <div role="progressbar" aria-label={tx("Step 1 of 12 · Create the server")} aria-valuemin={0} aria-valuemax={12} aria-valuenow={1} className="flex gap-[3px]">
                  {Array.from({ length: 12 }, (_, i) => <span key={i} className={cn("h-1 flex-1 rounded-[2px]", i === 0 ? "bg-primary" : "bg-track")} />)}
                </div>
                <span className="text-[13px] leading-[1.6] text-t2 ar:text-[13.5px]">{tx("This client was just converted from a lead. Nothing is set up yet.")}</span>
              </section>
              {statStrip(<>
                <Stat label={tx("Balance")} value={money("30,000")} sub={tx("First payment not recorded")} tone="warn" />
                {divider}
                <Stat label={tx("Platform")} value={dash("—")} sub={tx("No server yet")} />
                {divider}
                <Stat label={tx("Students")} value={dash("—")} sub={tx("Shows after launch")} />
                {divider}
                <Stat label={tx("Support")} value={dash("0")} sub={tx("Nothing open")} />
              </>)}
              <Card title={tx("Platform")}>
                <div className="flex min-h-[50px] items-center gap-3 border-t border-line">
                  <span className="box-border size-[7px] rounded-full border-[1.5px] border-t3" />
                  <span className="text-[13px] text-t3">{tx("No server yet")}</span>
                  <span className="ms-auto"><Button variant="secondary" size="compact">{plus}{tx("Create server")}</Button></span>
                </div>
              </Card>
              <Card title={tx("Recent activity")}><span className="text-[13px] leading-[1.7] text-t3 ar:text-[13.5px]">{tx("Nothing yet. Activity shows up here as you set the client up.")}</span></Card>
            </div>
            <div className="flex flex-col gap-4">
              <Card title={tx("Details")}>
                <div className="flex flex-col">
                  <Row first label={tx("Stage")}><StatusBadge tone="blue" dot>{tx("Onboarding")}</StatusBadge></Row>
                  <Row label={tx("Package")}><StatusBadge>{tx("Lifetime deal")}</StatusBadge></Row>
                  <Row label={tx("Domain")}><span className="text-[13.5px] text-t3">{tx("Not set")}</span></Row>
                  <Row label={tx("Owner")}><span className="text-[13.5px] text-t1">Sample Owner 01</span></Row>
                </div>
              </Card>
            </div>
          </div>
        </StateFrame>
        <StateFrame badge={<StatusBadge tone="bad" dot>{tx("Error")}</StatusBadge>} caption={tx("One card fails on its own. The rest of the page keeps working and nothing is hidden.")}>
          <div className={STATE_GRID}>
            <div className="flex flex-col gap-4">
              {statStrip(<>
                <Stat label={tx("Balance")} value={money("0")} sub={tx("Paid in full")} tone="ok" />
                {divider}
                <Stat label={tx("Platform")} value={dash("?")} sub={tx("Could not check")} tone="warn" />
                {divider}
                <Stat label={tx("Students")} value={dash("0")} sub={tx("UAT not open yet")} />
                {divider}
                <Stat label={tx("Support")} value={dash("1")} sub={tx("open · reply 2 h ago")} />
              </>)}
              <Card title={tx("Platform")}>
                <div className="flex items-start gap-3.5 rounded-[10px] bg-bad-tint p-4">
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-[9px] bg-bad-tint"><TriangleAlert aria-hidden="true" strokeWidth={1.75} className="size-4 text-bad" /></span>
                  <div className="flex flex-1 flex-col gap-[5px]">
                    <span className="text-[14.5px] font-semibold text-bad ar:text-[15px]">{tx("We could not read the server health")}</span>
                    <span className="text-[12.5px] leading-[1.65] text-t2 ar:text-[13px]">{tx("Last known: Healthy, 12 minutes ago. The rest of the page is up to date.")}</span>
                  </div>
                  <Button size="compact"><RotateCw aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Try again · rule")}</Button>
                </div>
              </Card>
            </div>
            <div className="flex flex-col gap-4">
              <div className="flex items-start gap-2.5 rounded-[10px] bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text ar:text-[13px]"><TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-[15px] shrink-0" /><span>{tx("A card that cannot load never blocks the page. Deploy and restart are paused for this client until the health card loads.")}</span></div>
            </div>
          </div>
        </StateFrame>
      </div>
    </HubScreen>
  );
}

/** The client hub UI settings and Overview states boards (screens 32 and 43). */
export function ClientHubStatesBoard() {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-10 bg-canvas">
      <InterfaceScreen tx={tx} />
      <OverviewStatesScreen tx={tx} />
    </div>
  );
}
