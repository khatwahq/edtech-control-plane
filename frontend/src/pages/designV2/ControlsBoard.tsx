import { useState } from "react";
import { Filter, MoreHorizontal, X } from "lucide-react";

import { Kbd } from "@/components/ds/Kbd";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { FormField, TextAreaControl, TextControl } from "@/components/ui/form-field";
import { SearchableSelect, type ChoiceOption } from "@/components/ui/searchable-select";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { usePreferences } from "@/i18n";
import { cn } from "@/lib/utils";

import { Board, BoardSection, Caption } from "./Board";
import { useBoardText } from "./useBoardText";

type Variant = "default" | "secondary" | "ghost" | "danger" | "dangerConfirm";
const FOCUS = "ring-2 ring-ring ring-offset-2 ring-offset-surface";
const HOVER: Record<Variant, string> = { default: "brightness-[1.12] dark:brightness-[0.92]", secondary: "bg-soft", ghost: "bg-soft", danger: "bg-bad-tint", dangerConfirm: "brightness-[1.12] dark:brightness-[0.92]" };

/** The "Controls" board of the Panel v2 design system (DS-2), built from the real components. */
export function ControlsBoard() {
  const tx = useBoardText();
  const { theme: appTheme } = usePreferences();
  const [filter, setFilter] = useState("All");
  const [stage, setStage] = useState("UAT");
  const [theme, setTheme] = useState("Auto");
  const [tab, setTab] = useState("Overview");
  const [sound, setSound] = useState(true);
  const [telegram, setTelegram] = useState(false);
  const [keep, setKeep] = useState(true);
  const [copy, setCopy] = useState(false);
  const rows: [string, Variant, string][] = [["Primary", "default", "Add client"], ["Secondary", "secondary", "New lead"], ["Ghost", "ghost", "Cancel"], ["Danger", "danger", "Abandon run"], ["Danger, confirm", "dangerConfirm", "Abandon"]];
  const stageOptions: ChoiceOption[] = [{ value: "UAT", label: "UAT" }, { value: "Live", label: "Live", locked: true, lockedReason: tx("after first deploy") }];
  return (
    <Board eyebrow={tx("KHATWA CONTROL · DESIGN SYSTEM · BRAND V1")} title={tx("Controls")} subtitle={tx("Buttons, fields, selects, segmented controls, tabs and badges.")} badge={tx(appTheme === "dark" ? "English · Dark" : "English · Light")}>
      <BoardSection first title={tx("Buttons")} note={tx("One primary per screen, always Carbon. Blue is not a button colour: it marks focus and selection. Destructive confirm is the only red fill.")}>
        <div>
          <div className="grid grid-cols-[120px_minmax(0,1fr)] border-b border-line pb-2">
            <span />
            <div className="grid grid-cols-[repeat(5,150px)] gap-3 text-[11.5px] text-t3">
              {["Rest", "Hover", "Focus", "Disabled", "Loading"].map((state) => <span key={state}>{tx(state)}</span>)}
            </div>
          </div>
          {rows.map(([label, variant, text]) => (
            <div key={label} className="grid grid-cols-[120px_minmax(0,1fr)] items-center border-b border-line py-2.5">
              <span className="text-[12.5px] text-t3">{tx(label)}</span>
              <div className="grid grid-cols-[repeat(5,150px)] items-center gap-3">
                <div><Button variant={variant}>{tx(text)}</Button></div>
                <div><Button variant={variant} className={HOVER[variant]}>{tx(text)}</Button></div>
                <div><Button variant={variant} className={FOCUS}>{tx(text)}</Button></div>
                <div><Button variant={variant} disabled>{tx(text)}</Button></div>
                <div><Button variant={variant} loading>{tx(text)}</Button></div>
              </div>
            </div>
          ))}
        </div>
        <div className="grid grid-cols-3 items-start gap-7">
          <div><Caption>{tx("Sizes")}</Caption>
            <div className="flex flex-wrap items-center gap-2.5">
              <Button variant="secondary" size="compact">{tx("Small")}</Button>
              <Button variant="secondary">{tx("Medium")}</Button>
              <Button size="large">{tx("Large")}</Button>
            </div>
          </div>
          <div><Caption>{tx("With shortcut")}</Caption>
            <div className="flex flex-wrap items-center gap-2.5">
              <Button>{tx("Call")}<Kbd>C</Kbd></Button>
              <Button variant="secondary">{tx("Open")}<Kbd>↵</Kbd></Button>
            </div>
          </div>
          <div><Caption>{tx("Icon only (needs a label)")}</Caption>
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="secondary" size="icon" aria-label={tx("More")}><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
              <Button variant="secondary" size="icon" aria-label={tx("Filter")}><Filter aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
              <Button variant="ghost" size="icon" aria-label={tx("Close")}><X aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
            </div>
          </div>
        </div>
      </BoardSection>

      <BoardSection title={tx("Forms")} note={tx("Label above, help below, error replaces help. 32 px high, 7 px corners. Focus is the only time a field turns blue.")}>
        <div className="grid grid-cols-3 items-start gap-6">
          <FormField label={tx("Client name")} required requiredLabel={tx("required")}><TextControl defaultValue="Bluebird Tutors" /></FormField>
          <FormField label={tx("WhatsApp group link")} help={tx("We clean the link for you after you paste it.")}><TextControl dir="ltr" placeholder={["https:", "", "chat.whatsapp.com/…"].join("/")} className="border-primary shadow-field-focus" /></FormField>
          <FormField label={tx("Server address")} error={tx("This address does not answer yet.")}><TextControl mono defaultValue="203.0.113." /></FormField>
          <FormField label={tx("Phone")}><TextControl mono prefix="+20" defaultValue="100 123 4567" /></FormField>
          <FormField label={tx("Note")}><TextAreaControl placeholder={tx("Anything the team should know…")} /></FormField>
          <FormField label={tx("Disabled")}><TextControl disabled readOnly value={tx("Not available now")} /></FormField>
        </div>
        <div className="grid grid-cols-2 items-start gap-8">
          <div>
            <Caption>{tx("Read-only values are badges")}</Caption>
            <div className="flex flex-col overflow-hidden rounded-[10px] border border-line">
              {([["Stage", <StatusBadge key="a" tone="blue" dot>UAT</StatusBadge>], ["Server", <StatusBadge key="b" mono>demo-staging-1</StatusBadge>], ["Version", <StatusBadge key="c" mono>v1.3.1</StatusBadge>], ["Fingerprint", <StatusBadge key="d" mono locked>SHA256:4f9a…c21b</StatusBadge>]] as const).map(([label, value], index) => (
                <div key={label} className={cn("box-content grid min-h-11 grid-cols-[160px_minmax(0,1fr)] items-center px-4", index > 0 && "border-t border-line")}>
                  <span className="text-[12.5px] text-t3">{tx(label)}</span><span>{value}</span>
                </div>
              ))}
            </div>
          </div>
          <div className="pt-[26px]"><p className="m-0 text-[12.5px] leading-[1.65] text-t3 ar:text-[13px]">{tx("A value nobody can edit is shown as a badge, never as a greyed-out input. A greyed input looks broken; a badge looks like information.")}</p></div>
        </div>
      </BoardSection>

      <BoardSection title={tx("Select, segmented, tabs")} note={tx("Select for long lists. Segmented for 2 to 5 choices that change the view right now. Tabs for different pages of one thing.")}>
        <div className="grid grid-cols-3 items-start gap-7">
          <div><Caption>{tx("Select, closed")}</Caption>
            <FormField label={tx("Stage")}><SearchableSelect label={tx("Stage")} value="UAT" onValueChange={() => undefined} options={stageOptions} placeholder="" /></FormField></div>
          <div><Caption>{tx("Select, open")}</Caption>
            <FormField label={tx("Stage")}><SearchableSelect defaultOpen inline label={tx("Stage")} value={stage} onValueChange={setStage} options={stageOptions} placeholder="" /></FormField></div>
          <div><Caption>{tx("Rules")}</Caption>
            <ul className="m-0 flex list-disc flex-col gap-1.5 ps-[18px] text-[12.5px] leading-[1.65] text-t2 ar:text-[13px]">
              <li>{tx("Selected item: check mark, not a fill.")}</li><li>{tx("A locked choice stays visible with a lock and a reason.")}</li><li>{tx("Type to search once there are 8+ items.")}</li>
            </ul></div>
        </div>
        <div className="grid grid-cols-3 items-start gap-7">
          <div><Caption>{tx("Filters (2 to 5 options)")}</Caption>
            <SegmentedControl label={tx("Filters (2 to 5 options)")} value={filter} onValueChange={setFilter} options={["All", "Sales", "Money", "Fleet"].map((v) => ({ value: v, label: tx(v) }))} /></div>
          <div><Caption>{tx("Small, with a locked option")}</Caption>
            <SegmentedControl size="sm" label={tx("Small, with a locked option")} value="UAT" onValueChange={() => undefined} options={[{ value: "UAT", label: "UAT" }, { value: "Live", label: "Live", locked: true, lockedReason: tx("after first deploy") }]} /></div>
          <div><Caption>{tx("Settings")}</Caption>
            <SegmentedControl size="sm" label={tx("Settings")} value={theme} onValueChange={setTheme} options={["Light", "Dark", "Auto"].map((v) => ({ value: v, label: tx(v) }))} /></div>
        </div>
        <div>
          <Caption>{tx("Tabs (client hub, detail pages)")}</Caption>
          <UnderlineTabs value={tab} onValueChange={setTab}>
            <UnderlineTabsList>
              {["Overview", "Platform", "Brand"].map((v) => <UnderlineTab key={v} value={v}>{tx(v)}</UnderlineTab>)}
              <UnderlineTab value="Money" count={3}>{tx("Money")}</UnderlineTab>
              {["People & support", "Activity"].map((v) => <UnderlineTab key={v} value={v}>{tx(v)}</UnderlineTab>)}
            </UnderlineTabsList>
          </UnderlineTabs>
        </div>
      </BoardSection>

      <BoardSection title={tx("Badges and small controls")} note={tx("A badge is information. Status badges carry a dot and a word. Mono badges are for IDs, versions and fingerprints.")}>
        <div>
          <Caption>{tx("Badges")}</Caption>
          <div className="flex flex-wrap items-center gap-2.5">
            <StatusBadge tone="ok" dot>{tx("Healthy")}</StatusBadge><StatusBadge tone="warn" dot>{tx("Attention")}</StatusBadge><StatusBadge tone="bad" dot>{tx("Critical")}</StatusBadge>
            <StatusBadge tone="blue" dot>UAT</StatusBadge><StatusBadge tone="ok" dot>Live</StatusBadge>
            <StatusBadge>{tx("Follow-up")}</StatusBadge><StatusBadge>{tx("Onboarding")}</StatusBadge><StatusBadge mono>v1.3.1</StatusBadge><StatusBadge locked>{tx("Locked")}</StatusBadge>
          </div>
        </div>
        <div className="grid grid-cols-3 items-start gap-7">
          <div><Caption>{tx("Switch · control")}</Caption>
            <div className="flex flex-wrap items-center gap-[22px]">
              <label className="inline-flex items-center gap-2.5 text-[13px] text-t2"><Switch checked={sound} onCheckedChange={setSound} />{tx("Reminder sound")}</label>
              <label className="inline-flex items-center gap-2.5 text-[13px] text-t2"><Switch checked={telegram} onCheckedChange={setTelegram} />{tx("Telegram alerts")}</label>
            </div></div>
          <div><Caption>{tx("Checkbox")}</Caption>
            <div className="flex flex-wrap items-center gap-[22px]">
              <label className="inline-flex items-center gap-[9px] text-[13px] text-t2"><Checkbox checked={keep} onCheckedChange={(v) => setKeep(v === true)} />{tx("Keep me logged in")}</label>
              <label className="inline-flex items-center gap-[9px] text-[13px] text-t2"><Checkbox checked={copy} onCheckedChange={(v) => setCopy(v === true)} />{tx("Send a copy")}</label>
            </div></div>
          <div><Caption>{tx("Keyboard hints")}</Caption>
            <div className="flex flex-wrap items-center gap-2">{["J", "K", "↵", "⌘K", "Esc"].map((key) => <Kbd key={key}>{key}</Kbd>)}</div></div>
        </div>
      </BoardSection>
    </Board>
  );
}
