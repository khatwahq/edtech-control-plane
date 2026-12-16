import { Maximize2, Monitor, Moon, Smartphone, Sun } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

import { PreviewFrame, type PreviewFrameProps } from "./PreviewFrame";
import type { PreviewPage, PreviewTheme } from "./previewProtocol";

const PAGES: { value: PreviewPage; label: string }[] = [
  { value: "landing", label: "Landing" },
  { value: "student", label: "Student" },
  { value: "staff", label: "Staff" },
];
const DEVICES = [
  { width: 1440, label: "Desktop", icon: Monitor },
  { width: 390, label: "Phone", icon: Smartphone },
] as const;

function Choice({ pressed, onClick, children, label }: { pressed: boolean; onClick: () => void; children: React.ReactNode; label?: string }) {
  return (
    <Button type="button" size="sm" variant={pressed ? "default" : "outline"} aria-pressed={pressed} aria-label={label} onClick={onClick} className="space-x-1">
      {children}
    </Button>
  );
}

/**
 * The client's real pages (the platform's own bundle) drawn with the brand being typed: a device toggle (1440 or 390,
 * scaled to fit), light or dark, the page (Landing, Student, Staff) and a full-screen view in a dialog. The frame is
 * `PreviewFrame`; this adds the controls. W-2 shows two of these (before and after) with different `brand` values.
 */
export function PlatformPreview({ src, brand, assets, onProblems, title = "Preview of the client's pages" }: Omit<PreviewFrameProps, "theme" | "page" | "width" | "title"> & { title?: string }) {
  const [width, setWidth] = useState<number>(1440);
  const [theme, setTheme] = useState<PreviewTheme>("light");
  const [page, setPage] = useState<PreviewPage>("landing");
  const [full, setFull] = useState(false);
  const frame = { src, brand, assets, theme, page, title };

  return (
    <section aria-label={title} className="space-y-3 rounded-lg border bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">How the client's pages will look</h3>
        <Button type="button" size="sm" variant="outline" className="space-x-1" onClick={() => setFull(true)}>
          <Maximize2 className="h-4 w-4" aria-hidden="true" /><span>Full screen</span>
        </Button>
      </div>
      <div className="flex flex-wrap gap-2" role="group" aria-label="Page">
        {PAGES.map((item) => <Choice key={item.value} pressed={page === item.value} onClick={() => setPage(item.value)}>{item.label}</Choice>)}
      </div>
      <div className="flex flex-wrap gap-2">
        <div className="flex gap-2" role="group" aria-label="Device">
          {DEVICES.map((item) => (
            <Choice key={item.width} pressed={width === item.width} onClick={() => setWidth(item.width)} label={`${item.label} (${item.width})`}>
              <item.icon className="h-4 w-4" aria-hidden="true" /><span>{item.label}</span>
            </Choice>
          ))}
        </div>
        <div className="flex gap-2" role="group" aria-label="Colour mode">
          <Choice pressed={theme === "light"} onClick={() => setTheme("light")}><Sun className="h-4 w-4" aria-hidden="true" /><span>Light</span></Choice>
          <Choice pressed={theme === "dark"} onClick={() => setTheme("dark")}><Moon className="h-4 w-4" aria-hidden="true" /><span>Dark</span></Choice>
        </div>
      </div>
      <PreviewFrame {...frame} width={width} onProblems={onProblems} />
      <Dialog open={full} onOpenChange={setFull}>
        <DialogContent className="h-[92vh] w-[96vw] max-w-none grid-rows-[auto_1fr] overflow-auto">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>{PAGES.find((item) => item.value === page)?.label} page, {theme}, {width === 1440 ? "desktop" : "phone"}.</DialogDescription>
          </DialogHeader>
          <div className="min-h-0 overflow-auto">
            {full && <PreviewFrame {...frame} width={width} title={`${title}, full screen`} />}
          </div>
        </DialogContent>
      </Dialog>
    </section>
  );
}
