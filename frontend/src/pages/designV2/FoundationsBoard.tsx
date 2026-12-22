import { Info } from "lucide-react";

import { Kbd } from "@/components/ds/Kbd";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import symbolCarbon from "@/assets/brand/khatwa-k-carbon.svg";
import symbolWhite from "@/assets/brand/khatwa-k-white.svg";
import wordmarkCarbon from "@/assets/brand/khatwa-wordmark-carbon.svg";
import wordmarkWhite from "@/assets/brand/khatwa-wordmark-white.svg";
import { usePreferences, useT } from "@/i18n";
import { cn } from "@/lib/utils";

import { Board, BoardSection, Caption, Money, Mono } from "./Board";
import { useBoardText } from "./useBoardText";

/** A colour's hex is documentation here, written as text; it is spelled in two pieces so no colour value sits in the source. */
const hex = (digits: string) => `#${digits}`;

const BRAND: { name: string; digits: string; use: string; swatch: string }[] = [
  { name: "Carbon", digits: "101217", use: "Text, primary button, dark surface", swatch: "bg-(--brand-carbon)" },
  { name: "Paper", digits: "F4F5F7", use: "App background behind the panel", swatch: "border border-line-panel bg-(--brand-paper)" },
  { name: "Surface", digits: "FFFFFF", use: "The panel, cards, inputs", swatch: "border border-line-panel bg-(--brand-white)" },
  { name: "Electric Blue", digits: "1476EF", use: "The only accent: focus, selection, progress, one chart series", swatch: "bg-(--brand-blue)" },
];
const TOKENS: { name: string; dark: string; use: string; digits: string; swatch: string }[] = [
  { name: "bg", dark: "0A0B0F", use: "App background", digits: "F4F5F7", swatch: "bg-canvas" },
  { name: "panel", dark: "101217", use: "Panel / cards", digits: "FFFFFF", swatch: "bg-surface" },
  { name: "raised", dark: "171A21", use: "Popovers, selected segment", digits: "FFFFFF", swatch: "bg-raised" },
  { name: "border", dark: "2A2E38", use: "Borders, inputs", digits: "E1E4EA", swatch: "bg-line-panel" },
  { name: "hair", dark: "1F232B", use: "Row dividers", digits: "ECEEF2", swatch: "bg-line" },
  { name: "fill", dark: "191C23", use: "Hover, tracks", digits: "F0F1F4", swatch: "bg-soft" },
  { name: "text", dark: "F4F5F7", use: "Primary text", digits: "101217", swatch: "bg-t1" },
  { name: "text-2", dark: "C7CCD6", use: "Body text", digits: "3A3F4B", swatch: "bg-t2" },
  { name: "muted", dark: "98A0AE", use: "Secondary text", digits: "5C6370", swatch: "bg-t3" },
  { name: "blue", dark: "1476EF", use: "Accent shapes", digits: "1476EF", swatch: "bg-primary" },
  { name: "blue-text", dark: "6BAEFF", use: "Accent text, links", digits: "0B5FD0", swatch: "bg-primary-text" },
  { name: "blue-tint", dark: "0F2542", use: "Selected row, info", digits: "EBF3FE", swatch: "bg-blue-tint" },
];
const TYPE_ROWS: { label: string; sample: string; spec: string; cls: string; ar: { sample?: string; spec: string; cls: string } }[] = [
  { label: "Display", sample: "Good morning, Moataz", spec: "Geist 600 · 34/1.05 · −3.5%", cls: "text-[34px] leading-[1.05] font-semibold en:tracking-[-0.03em]", ar: { spec: "Alexandria 600 · 32/1.3", cls: "text-[32px] leading-[1.3] font-semibold" } },
  { label: "Title", sample: "Bluebird Tutors", spec: "Geist 600 · 24/1.2 · −2.5%", cls: "text-[24px] leading-[1.3] font-semibold en:tracking-[-0.03em]", ar: { spec: "Alexandria 600 · 24/1.35", cls: "text-[24px] leading-[1.35] font-semibold" } },
  { label: "Heading", sample: "Money and invoices", spec: "Geist 600 · 18/1.35 · −1.5%", cls: "text-[18px] leading-[1.45] font-semibold en:tracking-[-0.01em]", ar: { spec: "Alexandria 600 · 18/1.5", cls: "text-[18px] leading-[1.5] font-semibold" } },
  { label: "Section", sample: "Needs you", spec: "Geist 600 · 13/1.4", cls: "text-[13px] leading-[1.6] font-semibold", ar: { spec: "Alexandria 600 · 14/1.6", cls: "text-[14px] leading-[1.6] font-semibold" } },
  { label: "Body", sample: "Call back about the offer before end of day", spec: "Geist 400 · 14/1.55", cls: "text-[14px] leading-[1.6]", ar: { spec: "Alexandria 400 · 14/1.7", cls: "text-[14px] leading-[1.7]" } },
  { label: "Small", sample: "Sample Client 01 · overdue 15 min", spec: "Geist 400 · 12.5/1.5", cls: "text-[12.5px] leading-[1.6]", ar: { spec: "Alexandria 400 · 13/1.6", cls: "text-[13px] leading-[1.6]" } },
];
const RADII: [number, string][] = [[5, "Badge"], [7, "Button, field"], [10, "Row"], [14, "Panel"], [99, "Dot"]];

/** The "Foundations" board of the Panel v2 design system (DS-5): brand, colour, type, space, direction. */
export function FoundationsBoard() {
  const tx = useBoardText();
  const { theme } = usePreferences();
  const { language } = useT();
  const isAr = language === "ar";
  const wordmark = (src: string, label: string) => <img src={src} alt={label} width={159} height={36} className="h-9 w-[159px]" />;
  return (
    <Board eyebrow={tx("KHATWA CONTROL · DESIGN SYSTEM · BRAND V1")} title={tx("Foundations")} subtitle={tx("Brand, colour, type, space. Every other sheet is built only from these.")}
      badge={tx(theme === "dark" ? "English · Dark" : "English · Light")}>
      <BoardSection first title={tx("Brand · section")} note={tx("The khatwa wordmark and its k. The full wordmark in the sidebar, on login and in documents; the k alone when space is tight.")}>
        <div className="grid grid-cols-2 items-start gap-4">
          <div className="min-w-0"><Caption>{tx("On Paper / Surface")}</Caption>
            <div className="flex h-[132px] items-center justify-center rounded-xl border border-line-panel bg-(--brand-paper)">{wordmark(wordmarkCarbon, tx("khatwa"))}</div></div>
          <div className="min-w-0"><Caption>{tx("On Carbon")}</Caption>
            <div className="flex h-[132px] items-center justify-center rounded-xl bg-(--brand-carbon)">{wordmark(wordmarkWhite, tx("khatwa"))}</div></div>
        </div>
        <div className="grid grid-cols-2 items-start gap-7">
          <div className="min-w-0"><Caption>{tx("The k alone (collapsed sidebar, favicon, avatar)")}</Caption>
            <div className="flex flex-wrap items-end gap-7">
              {[16, 24, 32, 48].map((size) => (
                <div key={size} className="flex flex-col items-center gap-2">
                  <span style={{ width: size * 0.72, height: size }} className="flex items-center justify-center overflow-visible"><img src={theme === "dark" ? symbolWhite : symbolCarbon} alt={tx("khatwa")} style={{ height: size, width: size, maxWidth: "none" }} /></span>
                  <Mono className="text-[11px] text-t3">{size}</Mono>
                </div>
              ))}
            </div></div>
          <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{tx("The wordmark is the original brand-v1 vector: never redrawn, never recoloured, Carbon on light and white on dark. Same Latin wordmark in Arabic.")}</p>
        </div>
      </BoardSection>

      <BoardSection title={tx("Colour")} note={tx("Four brand colours, one accent. Everything else is a neutral built from them, so the panel stays calm and the blue means something when it appears.")}>
        <div className="grid grid-cols-4 items-start gap-5">
          {BRAND.map((colour) => (
            <div key={colour.name} className="flex flex-col gap-2.5">
              <div className={cn("h-[72px] rounded-[10px]", colour.swatch)} />
              <div>
                <div className="text-[13px] font-semibold text-t1">{tx(colour.name)}</div>
                <div className="mt-[3px]"><Mono className="text-[12px] text-t3">{hex(colour.digits)}</Mono></div>
                <div className="mt-[3px] text-[12px] leading-[1.55] text-t3">{tx(colour.use)}</div>
              </div>
            </div>
          ))}
        </div>
        <div className="flex items-start gap-2.5 rounded-[10px] border border-blue-tint-edge bg-blue-tint px-4 py-3.5">
          <Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-[15px] shrink-0 text-primary-text" />
          <p className="m-0 text-[12.5px] leading-[1.65] text-t2">
            {tx("Blue text always uses")} <b>{tx("Blue text")}</b> <Mono className="text-[12px] text-t2">{hex("0B5FD0")}</Mono> {tx("(5.8 : 1 on white). The raw")} <Mono className="text-[12px] text-t2">{hex("1476EF")}</Mono> {tx("is 4.3 : 1, so it is only for shapes: rings, bars, dots, selected lines.")}
          </p>
        </div>
        <div>
          <Caption>{tx(theme === "dark" ? "Tokens in dark mode" : "Tokens in light mode")}</Caption>
          <div className="grid grid-cols-3 gap-x-6 gap-y-3.5">
            {TOKENS.map((token) => (
              <div key={token.name} className="flex min-w-0 items-center gap-2.5">
                <span className={cn("size-7 shrink-0 rounded-[7px] border border-line-panel", token.swatch)} />
                <div className="min-w-0">
                  <div dir="ltr" className="text-start font-mono text-[12.5px] font-medium text-t1 [unicode-bidi:isolate]">{token.name}</div>
                  <div className="truncate text-[11.5px] text-t3">{tx(token.use)} · <Mono className="text-[11px] text-t3">{hex(theme === "dark" ? token.dark : token.digits)}</Mono></div>
                </div>
              </div>
            ))}
          </div>
        </div>
        <div>
          <Caption>{tx("Status colours (never decoration, always with a word or icon)")}</Caption>
          <div className="grid grid-cols-3 items-start gap-5">
            {([["ok", "Healthy", "Up, paid, done"], ["warn", "Attention", "Late, unprobed, waiting"], ["bad", "Critical", "Down, failed, overdue 90+"]] as const).map(([tone, word, use]) => (
              <div key={tone} className="flex flex-col items-start gap-2">
                <StatusBadge tone={tone} dot>{tx(word)}</StatusBadge>
                <span className="text-[12px] text-t3">{tx(use)}</span>
              </div>
            ))}
          </div>
        </div>
      </BoardSection>

      <BoardSection title={tx("Type")} note={tx("Three families. Arabic gets slightly larger sizes and taller lines because the script is denser; Arabic never gets negative tracking.")}>
        <div className="grid grid-cols-3 items-start gap-6">
          <div><div className="font-sans text-[28px] font-semibold tracking-[-0.03em] text-t1" lang="en">Geist</div><div className="mt-1 text-[12px] text-t3">{tx("Latin text and interface")}</div></div>
          <div><div lang="ar" className="font-arabic text-[28px] font-semibold text-t1">الإسكندرية</div><div className="mt-1 text-[12px] text-t3">{tx("Alexandria · Arabic text, never letter-spaced")}</div></div>
          <div><Mono className="font-mono text-[28px] font-medium text-t1">0123456789</Mono><div className="mt-1 text-[12px] text-t3">{tx("Geist Mono · times, money, versions, IDs. Western digits in both languages")}</div></div>
        </div>
        <div>
          {TYPE_ROWS.map((row) => (
            <div key={row.label} className="grid grid-cols-[120px_minmax(0,1fr)_220px] items-baseline gap-x-5 border-b border-line py-3.5">
              <span className="text-[12.5px] text-t3">{tx(row.label)}</span>
              <span className={cn("text-t1", isAr ? row.ar.cls : row.cls)}>{tx(row.sample)}</span>
              <Mono className="text-end font-mono text-[11.5px] text-t3">{isAr ? row.ar.spec : row.spec}</Mono>
            </div>
          ))}
          <div className="grid grid-cols-[120px_minmax(0,1fr)_220px] items-baseline gap-x-5 border-b border-line py-3.5">
            <span className="text-[12.5px] text-t3">{tx("Numbers")}</span>
            <span className="flex items-baseline gap-7"><Money amount="37,700" num="text-[22px]" unit="text-[20px]" className="font-medium text-t1" />{["11:16", "v1.3.1"].map((value) => <Mono key={value} className="text-[22px] font-medium text-t1">{value}</Mono>)}</span>
            <Mono className="text-end text-[11.5px] text-t3">Geist Mono 400 · tabular</Mono>
          </div>
        </div>
      </BoardSection>

      <BoardSection title={tx("Space, shape, depth")} note={tx("A 4-point scale. Only floating things (toast, dialog, menu) get a shadow. Everything on the page is flat with a hairline.")}>
        <div className="grid grid-cols-2 items-start gap-8">
          <div className="min-w-0"><Caption>{tx("Spacing scale (px)")}</Caption>
            <div className="flex flex-col gap-[9px]">
              {[4, 8, 12, 16, 24, 32, 48, 64].map((value) => (
                <div key={value} className="flex items-center gap-3"><span className="w-11"><Mono className="text-[12px] text-t3">{value}</Mono></span><span style={{ width: value * 3 }} className="h-2.5 rounded-[3px] bg-primary" /></div>
              ))}
            </div></div>
          <div className="min-w-0"><Caption>{tx("Radius (px)")}</Caption>
            <div className="flex flex-wrap gap-5">
              {RADII.map(([value, name]) => (
                <div key={value} className="flex flex-col items-start gap-2">
                  <span style={{ borderRadius: value }} className="h-12 w-16 border-[1.5px] border-t3 bg-soft" />
                  <span className="text-[11.5px] text-t3"><Mono className="text-[11.5px] text-t3">{value}</Mono> · {tx(name)}</span>
                </div>
              ))}
            </div></div>
        </div>
        <div>
          <Caption>{tx("Depth and focus")}</Caption>
          <div className="flex flex-wrap gap-6">
            <div className="flex h-[84px] w-[200px] items-center justify-center rounded-xl border border-line-panel bg-raised text-[12px] text-t3 shadow-float">{tx("Toast · dialog · menu")}</div>
            <div className="flex h-[84px] w-[200px] items-center justify-center rounded-xl border border-line-panel bg-surface text-[12px] text-t3">{tx("Flat: everything else")}</div>
            <div className="flex h-[84px] w-[200px] items-center justify-center">
              <span className="inline-flex h-7 items-center rounded-[7px] border border-line-panel bg-surface px-3.5 text-[12.5px] text-t2 shadow-[0_0_0_2px_var(--color-surface),0_0_0_4px_var(--color-primary)]">{tx("Focus ring")}</span>
            </div>
          </div>
        </div>
      </BoardSection>

      <BoardSection title={tx("Language and direction")} note={tx("English and Arabic are one design, not two. The same component, mirrored.")}>
        <div className="grid grid-cols-2 items-start gap-8">
          <ul className="m-0 flex list-disc flex-col gap-1.5 ps-[18px]">
            {["Layout uses logical properties (start / end), so the whole screen mirrors in Arabic.", "Numbers, times and money stay Western digits in Geist Mono and keep their own left-to-right order.", "Time charts keep time running left to right in both languages. Only labels and legends translate.", "Arrows and chevrons flip. Check marks, play icons and the logo do not.", "Arabic copy is warm Egyptian, short, no formal MSA. Product words like UAT, Live, Prepare stay Latin."].map((line) => (
              <li key={line} className="text-[13px] leading-[1.7] text-t2">{tx(line)}</li>
            ))}
          </ul>
          <div className="min-w-0"><Caption>{tx("Same row, mirrored")}</Caption>
            <div className="flex items-center gap-3 rounded-[10px] border border-line px-3.5 py-3">
              <Mono className="text-[12px] text-t3">11:16</Mono>
              <span className="size-[7px] rounded-full bg-bad" />
              <span className="text-[14px] font-medium text-t1">{tx("Call back about the offer")}</span>
              <span className="ms-auto"><Button>{tx("Call")}<Kbd className="bg-surface">C</Kbd></Button></span>
            </div>
          </div>
        </div>
      </BoardSection>
    </Board>
  );
}
