import type { ReactNode } from "react";
import { ArrowRight, ExternalLink, Lock, MoreHorizontal, Phone, Plus, X } from "lucide-react";

import { DetailHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { FormField, TextControl } from "@/components/ui/form-field";
import { SearchableSelect } from "@/components/ui/searchable-select";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { cn } from "@/lib/utils";

import { Money, Mono } from "./Board";
import { SidebarFrame } from "./ShellBoard";
import { useBoardText } from "./useBoardText";

export type Tx = (en: string) => string;

const TABS: [string, number | undefined][] = [["Overview", undefined], ["Platform", undefined], ["Features", undefined], ["Brand & look", undefined], ["Money", 3], ["People & support", undefined], ["Activity", undefined]];

/** A card of the client hub: a hairline box, radius 12, a 14 px title and an optional action on the end. */
export function Card({ title, action, children }: { title: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <div className="flex items-center gap-2.5"><span className="text-[14px] font-semibold text-t1 ar:text-[15px]">{title}</span>{action && <span className="ms-auto">{action}</span>}</div>
      {children}
    </section>
  );
}

export function TextLink({ children }: { children: ReactNode }) {
  return <span className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-primary-text"><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3 rtl:rotate-180" />{children}</span>;
}

/** One label and value row of a details card. */
export function Row({ label, first, children, width = 120, tall }: { label: string; first?: boolean; children: ReactNode; width?: number; tall?: boolean }) {
  return (
    <div className={cn("flex items-center gap-3 min-h-[38px]", tall && "min-h-[44px]", !first && "border-t border-line")}>
      <span style={{ width, flex: `0 0 ${width}px` }} className="text-[12.5px] text-t3 ar:text-[13px]">{label}</span>
      <span className="inline-flex min-w-0 items-center">{children}</span>
    </div>
  );
}

/** The whole screen: the sidebar on Paper and the white panel with the client header. */
export function HubScreen({ tx, height, tab, overlay, actions, meta, children }: { tx: Tx; height: number; tab: string; overlay?: ReactNode; actions?: ReactNode; meta?: ReactNode; children: ReactNode }) {
  return (
    <div style={{ height }} className="relative flex w-[1440px] bg-canvas text-t1 antialiased [line-height:normal]">
      <SidebarFrame height={height} tx={tx} noToday />
      <div className="relative m-2 ms-0 box-border min-w-0 flex-1 overflow-hidden rounded-[14px] border border-line-panel bg-surface px-10 pb-10 pt-[34px]">
        <DetailHeader crumbs={[{ label: tx("Clients") }, { label: "Bluebird Tutors" }]} avatar="BT" title="Bluebird Tutors"
          meta={meta ?? <><StatusBadge tone="blue" dot>UAT</StatusBadge><StatusBadge tone="ok" dot>{tx("Healthy")}</StatusBadge><Mono className="text-[12px] text-t3">v1.3.1</Mono><span className="text-t3">·</span><span className="text-[12.5px] text-t3">{tx("since 2 Dec")}</span></>}
          actions={actions ?? <><Button variant="secondary"><ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Open platform")}</Button><Button>{tx("Next step: add brand")}</Button></>}
          tabs={<UnderlineTabs value={tab}><UnderlineTabsList>
            {TABS.map(([name, count]) => <UnderlineTab key={name} value={name} count={count}>{tx(name)}</UnderlineTab>)}
          </UnderlineTabsList></UnderlineTabs>} />
        <div className="mt-6">{children}</div>
        {overlay}
      </div>
    </div>
  );
}

export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub: string; tone?: "ok" | "bad" | "warn" }) {
  return (
    <div className="flex min-w-0 flex-1 flex-col items-start gap-1.5 py-3.5">
      <span className="text-[12.5px] font-medium text-t3">{label}</span>
      <span className="whitespace-nowrap text-[26px] font-semibold leading-[1.1] tracking-[-0.03em] text-t1">{value}</span>
      <span className={cn("text-[12.5px]", tone === "ok" ? "text-ok-text" : tone === "bad" ? "text-bad" : tone === "warn" ? "text-warn-text" : "text-t3")}>{sub}</span>
    </div>
  );
}

export function OverviewScreen({ tx }: { tx: Tx }) {
  const stat = (n: string) => <Mono className="text-[26px] font-semibold tracking-[-0.03em] font-sans">{n}</Mono>;
  const ActivityRow = ({ time, text, first }: { time: string; text: string; first?: boolean }) => (
    <div className={cn("flex min-h-[38px] items-center gap-3.5", !first && "border-t border-line")}><span className="font-mono text-[11.5px] text-t3">{time}</span><span className="text-[13px] text-t2">{text}</span></div>
  );
  return (
    <HubScreen tx={tx} height={942 + 8} tab="Overview">
      <div className="grid grid-cols-[minmax(0,1fr)_340px] items-start gap-6">
        <div className="flex flex-col gap-5">
          <section className="flex flex-col gap-3 rounded-xl border border-blue-tint-edge bg-blue-tint px-5 py-[18px]">
            <div className="flex items-center gap-3">
              <span className="text-[14.5px] font-semibold text-t1 ar:text-[15px]">{tx("Step 11 of 12 · Add brand")}</span>
              <span className="ms-auto flex gap-2">
                <Button variant="secondary" size="compact"><Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Request brand files")}</Button>
                <Button variant="secondary" size="compact"><ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />{tx("Open Brand tab")}</Button>
              </span>
            </div>
            <div role="progressbar" aria-label={tx("Step 11 of 12 · Add brand")} aria-valuemin={0} aria-valuemax={12} aria-valuenow={11} className="flex gap-[3px]">
              {Array.from({ length: 12 }, (_, i) => <span key={i} className={cn("h-1 flex-1 rounded-[2px]", i < 10 ? "bg-primary" : i === 10 ? "bg-primary opacity-[0.55]" : "bg-track")} />)}
            </div>
            <div className="text-[13px] leading-[1.6] text-t2 ar:text-[13.5px]">{tx("Waiting on Bluebird to send the logo and colours. Server, contract and first payment are done.")}</div>
          </section>
          <div className="flex gap-7 border-y border-line">
            <Stat label={tx("Balance")} value={<Money amount="0" num="font-sans" unit="text-[15px] font-medium" />} sub={tx("Paid in full")} tone="ok" />
            <span className="w-px bg-line" />
            <Stat label={tx("Platform")} value={stat("1 / 2")} sub={tx("servers · v1.3.1")} />
            <span className="w-px bg-line" />
            <Stat label={tx("Students")} value={stat("0")} sub={tx("UAT not open yet")} />
            <span className="w-px bg-line" />
            <Stat label={tx("Support")} value={stat("1")} sub={tx("open · reply 2 h ago")} />
          </div>
          <Card title={tx("Platform")} action={<TextLink>{tx("Open Platform tab")}</TextLink>}>
            <div className="-mt-1.5 flex flex-col">
              <div className="flex min-h-11 items-center gap-3 border-t border-line">
                <span className="size-[7px] rounded-full bg-success" />
                <Mono className="text-[12.5px] font-medium text-t1">bluebird-staging-1</Mono>
                <StatusBadge>{tx("Staging")}</StatusBadge>
                <span className="text-[12.5px] text-t3">{tx("Healthy")}</span>
                <span className="ms-auto text-[12.5px] text-t3">{tx("Cloud VPS 10 · EU Germany")}</span>
              </div>
              <div className="flex min-h-[50px] items-center gap-3 border-t border-line">
                <span className="box-border size-[7px] rounded-full border-[1.5px] border-t3" />
                <span className="text-[13px] text-t3">{tx("Production · not created")}</span>
                <span className="ms-auto"><Button variant="secondary" size="compact"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Create server")}</Button></span>
              </div>
            </div>
          </Card>
          <Card title={tx("Recent activity")} action={<TextLink>{tx("See all")}</TextLink>}>
            <div className="-mt-1.5 flex flex-col">
              <ActivityRow first time="09:12" text={tx("Brand files requested from the owner")} />
              <ActivityRow time={tx("Yesterday")} text={tx("bluebird-staging-1 deployed v1.3.1")} />
              <ActivityRow time={tx("4 Dec")} text={tx("First payment recorded · EGP 30,000")} />
              <ActivityRow time={tx("2 Dec")} text={tx("Lead converted to client")} />
            </div>
          </Card>
        </div>
        <div className="flex flex-col gap-5">
          <Card title={tx("Details")}>
            <div className="flex flex-col">
              <Row first label={tx("Stage")}><StatusBadge tone="blue" dot>UAT</StatusBadge></Row>
              <Row label={tx("Package")}><StatusBadge>{tx("Lifetime deal")}</StatusBadge></Row>
              <Row label={tx("Domain")}><Mono className="text-[12px] text-t3">bluebird.example</Mono></Row>
              <Row label={tx("Owner")}><span className="text-[13.5px] text-t1">Sample Owner 01</span></Row>
              <Row label={tx("WhatsApp")}><Mono className="text-[12px] text-t3">+20 100 000 0000</Mono></Row>
              <Row label={tx("Client since")}><span className="font-mono text-[12px] text-t3">{tx("2 Dec 2026")}</span></Row>
            </div>
          </Card>
          <Card title={tx("People")}>
            {([["SO", "Sample Owner 01", tx("Owner · control")], ["SM", "Sample Manager 02", tx("Admin on the platform")]] as const).map(([initials, name, role]) => (
              <div key={name} className="flex items-center gap-2.5">
                <span className="flex size-[26px] items-center justify-center rounded-full bg-track text-[10.5px] font-semibold text-t2">{initials}</span>
                <div className="flex flex-col"><span className="text-[13.5px] text-t1">{name}</span><span className="text-[12px] text-t3">{role}</span></div>
              </div>
            ))}
          </Card>
        </div>
      </div>
    </HubScreen>
  );
}

export function PlatformScreen({ tx }: { tx: Tx }) {
  const head = (label: string) => <div className="text-[12px] font-medium text-t3 ar:text-[12.5px]">{label}</div>;
  const COLS = "grid grid-cols-[minmax(0,1.5fr)_100px_110px_112px_minmax(0,1.3fr)_70px_40px] gap-x-4";
  const hint = (en: string) => <span className="text-[12px] text-t3 ar:text-[12.5px]">{tx(en)}</span>;
  const dialog = (
    <div className="absolute inset-0 flex items-center justify-center bg-(--scrim) p-6">
      <div role="dialog" aria-label={tx("Create server for Bluebird Tutors")} className="box-border flex w-[560px] max-w-full flex-col gap-4 rounded-[14px] border border-line-panel bg-raised p-[22px] shadow-float">
        <div className="flex items-start gap-3">
          <div className="flex flex-1 flex-col gap-1.5">
            <h3 className="m-0 text-[16px] font-semibold leading-[1.45] tracking-[-0.015em] text-t1 ar:text-[17px] ar:tracking-normal">{tx("Create server for Bluebird Tutors")}</h3>
            <p className="m-0 text-[13px] leading-[1.6] text-t3 ar:text-[13.5px]">{tx("Choose, do not type. Everything below comes from Settings → Catalogs.")}</p>
          </div>
          <Button variant="ghost" size="icon" aria-label={tx("Close")} className="size-6"><X aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
        </div>
        <div className="flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-4">
            <FormField label={tx("Provider")} required><SearchableSelect label={tx("Provider")} value="contabo" onValueChange={() => undefined} placeholder="" options={[{ value: "contabo", label: "Contabo", isDefault: true }]} defaultLabel={tx("Default")} /></FormField>
            <FormField label={tx("Environment")} required><SearchableSelect label={tx("Environment")} value="staging" onValueChange={() => undefined} placeholder="" options={[{ value: "staging", label: tx("Staging") }]} /></FormField>
          </div>
          <FormField label={tx("Plan")} required><SearchableSelect label={tx("Plan")} value="vps10" onValueChange={() => undefined} placeholder="" options={[{ value: "vps10", label: "Cloud VPS 10", meta: "4 vCPU · 8 GB · 75 GB" }]} /></FormField>
          <div className="flex flex-col gap-[7px]">
            <div className="grid grid-cols-4 gap-3.5 rounded-lg bg-soft px-3.5 py-[11px]">
              {([["vCPU", "4"], ["RAM", "8 GB"], ["Disk", "75 GB"], ["Cost / month", "EUR 5.00"]] as const).map(([label, value]) => (
                <div key={label} className="flex min-w-0 flex-col items-start gap-[3px]"><span className="text-[11.5px] text-t3">{tx(label)}</span><Mono className="text-[13.5px] font-medium text-t1">{value}</Mono></div>
              ))}
            </div>
            <div className="flex items-center gap-1.5 text-[12px] text-t3"><Lock aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Filled from the plan. Read-only here.")}</div>
          </div>
          <FormField label={tx("Region")} required><SearchableSelect label={tx("Region")} value="eu" onValueChange={() => undefined} placeholder="" options={[{ value: "eu", label: tx("EU · Germany (Nuremberg)") }]} /></FormField>
          <VideoStorage tx={tx} label={tx("Video storage")} labelClass="text-[12.5px] font-medium text-t2" />
          <div className="grid grid-cols-2 gap-4">
            <FormField label={tx("Operating system")} help={tx("The only supported system.")}><div><StatusBadge locked>Ubuntu 24.04 LTS</StatusBadge></div></FormField>
            <FormField label={tx("Server name")} required help={tx("Suggested for you. Letters, numbers and dashes.")}><TextControl mono defaultValue="bluebird-staging-1" /></FormField>
          </div>
        </div>
        <div className="flex items-center justify-end gap-2"><Button variant="ghost">{tx("Cancel")}</Button><Button>{tx("Create server")}</Button></div>
      </div>
    </div>
  );
  void hint;
  return (
    <HubScreen tx={tx} height={1125} tab="Platform" overlay={dialog}>
      <div className="flex flex-col gap-5">
        <Card title={tx("Servers")} action={<Button variant="secondary" size="compact"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Create server")}</Button>}>
          <div className="relative rounded-xl border border-line px-1.5 pt-1.5">
            <div className={cn(COLS, "border-b border-line px-4 py-2.5")}>{head(tx("Server"))}{head(tx("Environment"))}{head(tx("Health"))}{head("Contabo")}{head(tx("Plan"))}{head(tx("Version"))}<span /></div>
            <div className={cn(COLS, "h-12 items-center rounded-[10px] px-4")}>
              <Mono className="text-[12.5px] font-medium text-t1">bluebird-staging-1</Mono>
              <div><StatusBadge>{tx("Staging")}</StatusBadge></div>
              <div className="flex items-center gap-[7px] text-[12.5px] text-t2"><span className="size-[7px] rounded-full bg-success" />{tx("Healthy")}</div>
              <div><StatusBadge tone="ok" dot>{tx("Running")}</StatusBadge></div>
              <span className="text-[12.5px] text-t3">Cloud VPS 10 · 4 vCPU · 8 GB</span>
              <div><Mono className="text-[12px] text-t3">v1.3.1</Mono></div>
              <div className="flex justify-end"><Button variant="ghost" size="icon" aria-label="Actions" className="size-6"><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button></div>
            </div>
            <div className="flex h-[52px] items-center gap-3 border-t border-dashed border-line-panel px-4"><span className="text-[13px] text-t3">{tx("Production · not created yet")}</span></div>
          </div>
        </Card>
        <Card title={tx("Domain and deploy")}>
          <div className="flex flex-col">
            <Row first label={tx("Staging address")}><Mono className="text-[12px] text-t3">bluebird-staging.example</Mono></Row>
            <Row label={tx("Production domain")}><StatusBadge>{tx("Not set")}</StatusBadge></Row>
            <Row label={tx("Certificate")}><StatusBadge tone="ok" dot>{tx("Valid")}</StatusBadge></Row>
            <Row label={tx("Last deploy")}><Mono className="text-[12px] text-t3">{tx("v1.3.1 · yesterday 16:40")}</Mono></Row>
          </div>
        </Card>
        <Card title={tx("Data and video")}>
          <div className="flex flex-col gap-3.5">
            <div className="flex min-h-11 items-center gap-3"><span style={{ width: 130, flex: "0 0 130px" }} className="text-[12.5px] text-t3">{tx("Recovery copy")}</span><span className="inline-flex items-center gap-2.5"><StatusBadge tone="ok" dot>{tx("Saved ✓")}</StatusBadge><Mono className="text-[12.5px] text-t2">{tx("21 Dec · 03:10")}</Mono></span></div>
            <div className="border-t border-line pt-3.5"><VideoStorage tx={tx} label={tx("Video storage")} labelClass="text-[12.5px] text-t3 pt-1" row move /></div>
          </div>
        </Card>
      </div>
    </HubScreen>
  );
}

/** The video storage choice: two options and what each means; only new uploads change. */
function VideoStorage({ tx, label, labelClass, row, move }: { tx: Tx; label: string; labelClass: string; row?: boolean; move?: boolean }) {
  const body = (
    <div className="flex min-w-0 flex-col gap-2.5">
      <div className="flex"><SegmentedControl label={label} value="vstream" onValueChange={() => undefined} options={[{ value: "vstream", label: tx("VStream") }, { value: "server", label: tx("On the server") }]} /></div>
      <div className="flex flex-col gap-1">
        {([["VStream", "Videos are stored and streamed by Khatwa's video service. Light on the client server."], ["On the server", "Videos stay on the client's own server. Simpler, but it uses that server's disk and bandwidth."]] as const).map(([name, text]) => (
          <div key={name} className="flex items-start gap-2 text-[12px] leading-[1.6] text-t3 ar:text-[12.5px]"><span className="whitespace-nowrap font-medium text-t2">{tx(name)}</span><span>{tx(text)}</span></div>
        ))}
      </div>
      <div className="pt-0.5 text-[12px] text-t3 ar:text-[12.5px]">{tx("You can change this later from the panel.")}</div>
      {move && <div className="text-[12px] leading-[1.6] text-t3 ar:text-[12.5px]">{tx("Switching affects new uploads only. Existing videos stay where they are and keep playing.")}</div>}
      {move && <div className="flex"><Button variant="secondary" size="compact">{tx("Move existing videos…")}</Button></div>}
    </div>
  );
  if (!row) return <div className="flex flex-col gap-1.5"><span className={labelClass}>{label}</span>{body}</div>;
  return <div className="flex items-start gap-3"><span style={{ width: 130, flex: "0 0 130px" }} className={labelClass}>{label}</span>{body}</div>;
}

/** The client hub boards of the Panel v2 design system (screens 1 and 2): Overview, then Platform with the Create server form. */
export function ClientHubBoard() {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-10 bg-canvas">
      <OverviewScreen tx={tx} />
      <PlatformScreen tx={tx} />
    </div>
  );
}
