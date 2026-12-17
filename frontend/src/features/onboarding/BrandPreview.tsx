import { cn } from "@/lib/utils";

import { HEX } from "./brandFields";
import type { OnboardingDetail } from "./onboardingApi";

interface PreviewProps {
  primary: string;
  accent: string;
  namePrimary: string;
  nameAccent: string;
  fontDisplay: string;
  logoUrl: string | null;
  /** The surfaces the checked pairs sit on, from the server (one definition: the contrast check uses the same). */
  surfaces: OnboardingDetail["preview"];
  /** The box's heading ("Now", "After a change"); the Brand step's own by default. */
  heading?: string;
}

/** A colour the person typed, only once it is one the server would accept (else the header keeps its neutral look). */
const valid = (value: string) => (HEX.test(value) ? value : undefined);

interface HeaderProps extends PreviewProps {
  title: string;
  background: string | undefined;
  mainText: string | undefined;
  accentText: string | undefined;
  /** Text and surface the person's colours do not decide, used until they type a usable colour. */
  neutral: string;
}

function Header({ title, background, mainText, accentText, neutral, namePrimary, nameAccent, fontDisplay, logoUrl }: HeaderProps) {
  return (
    <figure className="m-0">
      <figcaption className="mb-1 text-xs font-medium text-muted-foreground">{title}</figcaption>
      <div className={cn("flex h-12 items-center gap-2 rounded-md border px-3", neutral)} style={{ backgroundColor: background }}>
        {logoUrl && <img src={logoUrl} alt="" className="h-7 w-auto max-w-[72px] object-contain" />}
        <span className="truncate text-base font-bold" style={{ color: mainText, fontFamily: `"${fontDisplay}", sans-serif` }}>
          {namePrimary || "Brand name"}
          {nameAccent && <span style={{ color: accentText }}> {nameAccent}</span>}
        </span>
      </div>
    </figure>
  );
}

/**
 * What the client's two headers will look like with these colours, in light and dark. The student header is drawn
 * on the main colour (white text, the accent for the second part of the name); the staff header is white in light
 * mode and dark grey in dark mode. The pairs here are the ones the Brand step checks for contrast, so a pair that
 * is hard to read in the preview is the one the form complains about. The font is only named: the panel cannot load
 * outside fonts, the client's pages will.
 */
export function BrandPreview(props: PreviewProps) {
  const primary = valid(props.primary);
  const accent = valid(props.accent);
  const font = props.fontDisplay || "Cairo";
  const { light_surface: light, dark_surface: dark, header_text: white } = props.surfaces;
  const shared = { ...props, fontDisplay: font };
  return (
    <section aria-label={props.heading ? `Headers: ${props.heading}` : "Preview of the headers"} className="space-y-4 rounded-lg border bg-white p-4">
      <h3 className="text-sm font-semibold">{props.heading ?? "How the headers will look"}</h3>
      <div className="grid gap-3">
        <Header {...shared} title="Student header, light" background={primary} mainText={white} accentText={accent} neutral="bg-gray-500" />
        <Header {...shared} title="Student header, dark" background={dark} mainText={white} accentText={accent} neutral="" />
        <Header {...shared} title="Staff header, light" background={light} mainText={primary} accentText={primary} neutral="" />
        <Header {...shared} title="Staff header, dark" background={dark} mainText={white} accentText={accent} neutral="" />
      </div>
      <p className="text-xs text-muted-foreground">Font: {font}. The real font loads on the client's own pages.</p>
    </section>
  );
}
