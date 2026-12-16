import { useEffect, useLayoutEffect, useRef, useState } from "react";

import type { BrandJson } from "./buildBrandJson";
import {
  clampHeight, type PreviewPage, type PreviewProblem, type PreviewTheme, readFrameMessage, renderMessage,
} from "./previewProtocol";

export const RENDER_DEBOUNCE_MS = 150;
const DEFAULT_HEIGHT = 640;

export interface PreviewFrameProps {
  /** `/preview/<version>/`: the platform's bundle, served by the panel. */
  src: string;
  brand: BrandJson;
  /** The uploaded pictures as data URLs, by the path brand.json names them with. */
  assets: Record<string, string>;
  theme: PreviewTheme;
  page: PreviewPage;
  /** The width the page is laid out at (1440 desktop, 390 phone); the frame is scaled down to fit its box. */
  width: number;
  title: string;
  /** Called with the frame's problems after a render that failed, and with [] after one that worked. */
  onProblems?: (problems: PreviewProblem[]) => void;
}

/**
 * One sandboxed frame of the platform's preview, speaking protocol v1 (previewProtocol.ts). Reusable: the Brand step
 * shows one; W-2's before/after shows two, each with its own `brand`.
 *
 * `sandbox="allow-scripts"` and never allow-same-origin: the bundle runs with an opaque origin, so it cannot read the
 * panel's cookies, storage or DOM. A message is believed only if its source is this frame's window and `v` is 1; a
 * reply for an older render than one already answered is dropped.
 */
export function PreviewFrame({ src, brand, assets, theme, page, width, title, onProblems }: PreviewFrameProps) {
  const frame = useRef<HTMLIFrameElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const seq = useRef(0);
  const answered = useRef(-1);
  const latest = useRef<ReturnType<typeof renderMessage> | null>(null);
  const report = useRef(onProblems);
  const [height, setHeight] = useState(DEFAULT_HEIGHT);
  const [boxWidth, setBoxWidth] = useState(width);

  useEffect(() => { report.current = onProblems; });

  // the frame is scaled down to the width of its box (never up)
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const measure = () => { if (element.clientWidth > 0) setBoxWidth(element.clientWidth); };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const send = () => {
    const target = frame.current?.contentWindow;
    if (target && latest.current) target.postMessage(latest.current, "*"); // opaque origin: "*" is the only target; nothing secret
  };

  // a render on every change, debounced; the newest one is what a (re)loaded frame gets on `ready`
  useEffect(() => {
    const timer = window.setTimeout(() => {
      seq.current += 1;
      latest.current = renderMessage(seq.current, brand, assets, theme, page);
      send();
    }, RENDER_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [brand, assets, theme, page]);

  useEffect(() => {
    const listener = (event: MessageEvent) => {
      const message = readFrameMessage(event, frame.current?.contentWindow);
      if (!message) return; // another source, another version or nonsense: ignored
      if (message.kind === "ready") { send(); return; } // also after a reload of the frame: the latest render again
      if (message.seq < answered.current) return; // an answer to an older render
      answered.current = message.seq;
      if (message.kind === "size") setHeight(clampHeight(message.height));
      else if (message.kind === "error") report.current?.(message.problems);
      else report.current?.([]);
    };
    window.addEventListener("message", listener);
    return () => window.removeEventListener("message", listener);
  }, []);

  const scale = Math.min(1, boxWidth / width);
  return (
    <div ref={box} className="w-full overflow-hidden rounded-md border bg-white" style={{ height: height * scale }}>
      <iframe
        ref={frame}
        src={src}
        title={title}
        sandbox="allow-scripts"
        referrerPolicy="no-referrer"
        className="block border-0"
        style={{ width, height, transform: `scale(${scale})`, transformOrigin: "top left" }}
      />
    </div>
  );
}
