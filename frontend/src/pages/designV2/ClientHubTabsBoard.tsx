import type { ReactNode } from "react";
import { ChevronRight, Check, Phone, FolderOpen, Info, Landmark, Pencil, Plus, ExternalLink, TriangleAlert, MoreHorizontal } from "lucide-react";

import { Button } from "@/components/ui/button";
import { TextControl } from "@/components/ui/form-field";
import { FormField } from "@/components/ui/form-field";
import { SearchableSelect } from "@/components/ui/searchable-select";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";

import { Mono, Money } from "./Board";
import { useBoardText } from "./useBoardText";
import { Card, HubScreen, Row, Stat, type Tx } from "./ClientHubBoard";

const plus = <Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />;

/** The Features tab (screen 31): the plan, its modules, and what happens after Apply. */
export function FeaturesScreen({ tx }: { tx: Tx }) {
  const modules: [string, string, boolean, ReactNode][] = [
    ["Student dashboard", "Progress, lessons, certificates", true, <StatusBadge key="a">{tx("In plan")}</StatusBadge>],
    ["Quizzes and reports", "Auto-graded, per-class reports", true, <StatusBadge key="b">{tx("In plan")}</StatusBadge>],
    ["Live classes", "Meeting links and attendance", true, <StatusBadge key="c" tone="blue">{tx("Extra for this client")}</StatusBadge>],
    ["AI speaking review", "Sold separately by Khatwa AI", false, <StatusBadge key="d">{tx("Not in plan")}</StatusBadge>],
  ];
  const after = (badge: ReactNode, text: string, last?: boolean) => (
    <div className={cn("flex items-center gap-3 pb-3", !last && "border-b border-line")}>{badge}<span className="ms-auto max-w-[180px] text-end text-[12px] leading-[1.35] text-t3">{tx(text)}</span></div>
  );
  return (
    <HubScreen tx={tx} height={1057} tab="Features" actions={<></>}>
      <div className="grid grid-cols-[minmax(0,1fr)_340px] items-start gap-6">
        <div className="flex min-w-0 flex-col gap-5">
          <Card title={tx("Plan and modules")} action={<Button variant="ghost" size="compact">{plus}{tx("Add a module")}</Button>}>
            <div className="max-w-[420px]"><FormField label={tx("Plan")}><SearchableSelect label={tx("Plan")} value="std" onValueChange={() => undefined} placeholder="" options={[{ value: "std", label: "Lifetime Standard" }]} /></FormField></div>
            <div className="flex flex-col">
              {modules.map(([name, hint, on, badge], index) => (
                <div key={name} className={cn("flex min-h-[58px] items-center gap-3", index > 0 && "border-t border-line")}>
                  <Switch checked={on} aria-label={tx(name)} />
                  <div className="flex flex-col gap-0.5"><span className="text-[13.5px] font-medium text-t1">{tx(name)}</span><span className="text-[12px] text-t3">{tx(hint)}</span></div>
                  <span className="ms-auto flex items-center gap-2.5">{badge}</span>
                </div>
              ))}
            </div>
          </Card>
          <div className="flex items-center gap-3 rounded-xl border border-line px-[18px] py-3.5">
            <StatusBadge tone="warn" dot>{tx("Changes not applied yet")}</StatusBadge>
            <span className="ms-auto flex items-center gap-2"><Button variant="ghost">{tx("Discard")}</Button><Button>{tx("Apply")}</Button></span>
          </div>
        </div>
        <div className="flex flex-col gap-5">
          <Card title={tx("Right now")}>
            <div className="flex flex-col">
              <Row first label={tx("Plan")}><span className="text-[13.5px] font-medium text-t1">Lifetime Standard</span></Row>
              <Row label={tx("Modules on")}><Mono className="text-[13px] text-t1">3</Mono></Row>
              <Row label={tx("Status")}><StatusBadge tone="ok" dot>{tx("Live on the server")}</StatusBadge></Row>
            </div>
            <div className="flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-[12.5px] leading-[1.65] text-t2"><Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0 text-t3" />{tx("The plan was updated by Khatwa. Press Apply to give this client the new modules.")}</div>
          </Card>
          <Card title={tx("What you see after Apply")}>
            <div className="flex flex-col gap-3">
              {after(<StatusBadge tone="blue" dot>{tx("Applying…")}</StatusBadge>, "Takes a few seconds. You can leave the page.")}
              {after(<StatusBadge tone="ok" dot><Check aria-hidden="true" strokeWidth={2} className="size-3" />{tx("Live on the server")}</StatusBadge>, "Students already see the change.")}
              {after(<StatusBadge tone="bad" dot>{tx("Could not apply")}</StatusBadge>, "Plain reason and a Try again button.", true)}
              <div className="flex"><Button variant="secondary" size="compact">{tx("Try again · rule")}</Button></div>
            </div>
          </Card>
          <section className="flex items-center gap-3 rounded-xl border border-line px-[18px] py-3.5">
            <ChevronRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 text-t3 rtl:rotate-180" />
            <span className="w-[72px] text-[13.5px] font-medium text-t1">{tx("Technical details")}</span>
            <StatusBadge>{tx("Owners")}</StatusBadge>
            <span className="ms-auto max-w-[110px] text-[12px] leading-[1.35] text-t3">{tx("Signing, file version, hashes")}</span>
          </section>
        </div>
      </div>
    </HubScreen>
  );
}

/** The Brand and look tab (screen 17): brand files, colours and the login preview. */
export function BrandScreen({ tx }: { tx: Tx }) {
  const waiting = <StatusBadge tone="warn" dot>{tx("Waiting for Bluebird")}</StatusBadge>;
  const files: [typeof FolderOpen, string, string, ReactNode][] = [
    [FolderOpen, "Logo", tx("SVG or PNG. Requested 09:12 today."), waiting],
    [Pencil, "Colours", tx("Primary and accent."), waiting],
    [Check, "Platform name", "Bluebird Tutors", <StatusBadge key="n" tone="ok" dot>{tx("Done")}</StatusBadge>],
    [ExternalLink, "Domain", "bluebird.example", <StatusBadge key="d" tone="ok" dot>{tx("Done")}</StatusBadge>],
  ];
  const swatch = <span className="size-8 shrink-0 rounded-lg bg-soft" />;
  const hex = ["#", "------"].join("");
  return (
    <HubScreen tx={tx} height={839} tab="Brand & look">
      <div className="mb-5 flex items-center gap-3">
        <SegmentedControl label={tx("Brand")} value="brand" onValueChange={() => undefined} options={[{ value: "brand", label: tx("Brand") }, { value: "interface", label: tx("Interface") }]} />
        <span className="text-[12.5px] text-t3 ar:text-[13px]">{tx("Logo and colours, plus how the student platform looks and starts.")}</span>
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)_380px] items-start gap-6">
        <div className="flex min-w-0 flex-col gap-5">
          <Card title={tx("Brand files")} action={<Button variant="secondary" size="compact"><Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Request brand files")}</Button>}>
            <div className="flex flex-col">
              {files.map(([Icon, name, hint, badge], index) => (
                <div key={name} className={cn("flex min-h-[58px] items-center gap-3", index > 0 && "border-t border-line")}>
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-[9px] bg-soft"><Icon aria-hidden="true" strokeWidth={1.75} className="size-3.5 text-t2" /></span>
                  <div className="flex flex-col gap-0.5"><span className="text-[13.5px] font-medium text-t1">{tx(name)}</span><span className="text-[12px] text-t3">{hint}</span></div>
                  <span className="ms-auto flex items-center gap-2.5">{badge}</span>
                </div>
              ))}
            </div>
          </Card>
          <Card title={tx("Colours")} action={<Button size="compact" disabled>{tx("Save colours")}</Button>}>
            <div className="grid grid-cols-2 gap-4">
              {(["Primary", "Accent"] as const).map((name) => (
                <FormField key={name} label={tx(`${name} · rule`)}><div className="flex items-center gap-2">{swatch}<TextControl mono placeholder={hex} /></div></FormField>
              ))}
            </div>
            <div className="text-[12px] text-t3 ar:text-[12.5px]">{tx("Pick from the colour picker or paste a hex. The panel checks contrast on white and dark before saving.")}</div>
          </Card>
        </div>
        <Card title={tx("Preview")}>
          <div className="flex flex-col gap-3.5 rounded-lg bg-soft p-[18px]">
            <div className="flex items-center gap-3"><span className="size-8 rounded-lg border border-line bg-surface" /><span className="text-[14px] font-medium text-t1">Bluebird Tutors</span></div>
            <span className="h-2 w-[182px] rounded-full bg-track" /><span className="h-2 w-[120px] rounded-full bg-track" />
            <span className="h-8 w-[122px] rounded-lg border border-dashed border-line-panel" />
          </div>
          <div className="text-[12px] text-t3 ar:text-[12.5px]">{tx("Shows the real login page once the logo and colours arrive.")}</div>
        </Card>
      </div>
    </HubScreen>
  );
}

/** The Money tab (screen 15): contract numbers, invoices, the contract and its payments. */
export function MoneyScreen({ tx }: { tx: Tx }) {
  const big = (amount: string) => <Money amount={amount} num="font-sans" unit="text-[15px] font-medium" />;
  const COLS = "grid grid-cols-[110px_minmax(0,1.4fr)_90px_130px_110px_40px] gap-x-4";
  const invoices: [string, string, string, string, string, "ok" | "bad" | "warn", string, boolean?][] = [
    ["INV-0014", "Upfront · lifetime deal", "4 Dec", "30,000", "Paid · state", "ok", "ok"],
    ["INV-0021", "Support share · Nov", "5 Dec", "1,850", "Overdue · state", "bad", "bad", true],
    ["INV-0024", "Support share · Dec", "5 Jan", "2,300", "Open · state", "warn", "warn"],
  ];
  return (
    <HubScreen tx={tx} height={775} tab="Money" actions={<><Button variant="secondary">{plus}{tx("New invoice")}</Button><Button>{tx("Record payment · rule")}</Button></>}>
      <div className="grid grid-cols-[minmax(0,1fr)_340px] items-start gap-6">
        <div className="flex min-w-0 flex-col gap-5">
          <div className="flex gap-7 border-y border-line">
            <Stat label={tx("Contract value")} value={big("30,000")} sub={tx("Lifetime deal")} />
            <span className="w-px bg-line" />
            <Stat label={tx("Paid")} value={big("30,000")} sub={tx("Upfront · paid in full")} tone="ok" />
            <span className="w-px bg-line" />
            <Stat label={tx("Overdue")} value={big("1,850")} sub={tx("1 invoice · 13 days")} tone="bad" />
            <span className="w-px bg-line" />
            <Stat label={tx("Support share · Dec")} value={big("2,300")} sub={tx("Statement closes 31 Dec")} />
          </div>
          <div className="flex items-start gap-2.5 rounded-[10px] bg-warn-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-warn-text ar:text-[13px]"><TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0" /><span>{tx("INV-0021 is 13 days overdue. A reminder can go out on WhatsApp from here. Nothing is sent until you press the button.")}</span></div>
          <Card title={tx("Invoices")} action={<Button variant="secondary" size="compact">{plus}{tx("New invoice")}</Button>}>
            <div className="rounded-xl border border-line px-1.5 pb-2 pt-1.5">
              <div className={cn(COLS, "border-b border-line px-4 py-2.5 text-[12px] font-medium text-t3 ar:text-[12.5px]")}>
                <div>{tx("Invoice")}</div><div>{tx("For")}</div><div>{tx("Due")}</div><div>{tx("Amount")}</div><div>{tx("Status")}</div><span />
              </div>
              <div className="flex flex-col gap-0.5 pt-1">
                {invoices.map(([id, forWhat, due, amount, label, tone, , hot]) => (
                  <div key={id} className={cn(COLS, "min-h-[46px] items-center rounded-[10px] px-4", hot && "bg-brand-soft")}>
                    <Mono className="text-[12.5px] font-medium text-t1">{id}</Mono>
                    <span className="text-[13.5px] text-t2">{tx(forWhat)}</span>
                    <span className="font-mono text-[11.5px] text-t3">{tx(due)}</span>
                    <Money amount={amount} num="font-mono text-[12.5px] font-medium text-t1" unit="text-[12px] text-t2" />
                    <div><StatusBadge tone={tone} dot>{tx(label)}</StatusBadge></div>
                    <div className="flex justify-end"><Button variant="ghost" size="icon" aria-label="Actions" className="size-6"><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button></div>
                  </div>
                ))}
              </div>
            </div>
          </Card>
        </div>
        <div className="flex flex-col gap-5">
          <Card title={tx("Contract")}>
            <div className="flex flex-col">
              <Row first label={tx("Package")}><StatusBadge>{tx("Lifetime deal")}</StatusBadge></Row>
              <Row label={tx("Upfront")}><Money amount="30,000" num="font-mono text-[12px] font-medium text-t1" unit="text-[12px] text-t2" /></Row>
              <Row label={tx("Support share")}><span className="inline-flex items-center gap-2"><Mono className="text-[12px] font-medium text-t1">8%</Mono><StatusBadge>{tx("to confirm")}</StatusBadge></span></Row>
              <Row label={tx("Next statement")}><span className="font-mono text-[12px] text-t3">{tx("31 Dec")}</span></Row>
              <Row label={tx("Signed")}><span className="font-mono text-[12px] text-t3">{tx("2 Dec 2026")}</span></Row>
            </div>
          </Card>
          <Card title={tx("Payments")} action={<Button variant="secondary" size="compact">{plus}{tx("Record payment · rule")}</Button>}>
            <div className="flex items-center gap-3">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-[9px] bg-ok-tint"><Landmark aria-hidden="true" strokeWidth={1.75} className="size-3.5 text-ok-text" /></span>
              <div className="flex flex-col gap-0.5"><Money amount="30,000" num="font-mono text-[12.5px] font-medium text-t1" unit="text-[12.5px] text-t2" /><span className="text-[12px] text-t3">{tx("Bank transfer")}</span></div>
              <span className="ms-auto font-mono text-[11.5px] text-t3">{tx("4 Dec")}</span>
            </div>
          </Card>
        </div>
      </div>
    </HubScreen>
  );
}

/** The client hub tab boards (Features, Brand and look, Money), one under the other. */
export function ClientHubTabsBoard() {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-10 bg-canvas">
      <FeaturesScreen tx={tx} />
      <BrandScreen tx={tx} />
      <MoneyScreen tx={tx} />
    </div>
  );
}
