import { act, render, screen } from "@testing-library/react";

import { buildBrandJson } from "./buildBrandJson";
import parity from "./fixtures/brand-json-parity.json";
import type { BrandField } from "./onboardingApi";
import { PlatformPreview } from "./PlatformPreview";
import { PreviewFrame, RENDER_DEBOUNCE_MS } from "./PreviewFrame";
import { clampHeight, fieldOfProblem, MAX_HEIGHT, MIN_HEIGHT, readFrameMessage } from "./previewProtocol";
import { PREVIEW_REASONS } from "./previewReasons";

const brand = { name: { primary: "Example Co" }, colors: { primary: "#1f3a8a", accent: "#f2b01e" } };
const base = { src: "/preview/v1.3.0/", brand, assets: {}, theme: "light", page: "landing", width: 1440, title: "Preview" } as const;

function post(source: unknown, data: unknown) {
  act(() => { window.dispatchEvent(new MessageEvent("message", { data, source: source as MessageEventSource })); });
}
const frameOf = () => screen.getByTitle("Preview") as HTMLIFrameElement;
const msg = (type: string, extra: object = {}, v: number = 1) => ({ type: `khatwa.preview.${type}`, v, ...extra });

describe("the preview frame (protocol v1)", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("is sandboxed with allow-scripts only: never allow-same-origin", () => {
    render(<PreviewFrame {...base} />);
    expect(frameOf().getAttribute("sandbox")).toBe("allow-scripts");
    expect(frameOf().getAttribute("sandbox")?.split(/\s+/)).not.toContain("allow-same-origin");
    expect(frameOf().getAttribute("src")).toBe("/preview/v1.3.0/");
  });

  it("sends a render after the debounce on every change, with a rising seq, to every origin and nothing else", () => {
    const { rerender } = render(<PreviewFrame {...base} />);
    const spy = vi.spyOn(frameOf().contentWindow as Window, "postMessage");
    act(() => { vi.advanceTimersByTime(RENDER_DEBOUNCE_MS - 1); });
    expect(spy).not.toHaveBeenCalled();
    act(() => { vi.advanceTimersByTime(1); });
    expect(spy).toHaveBeenCalledTimes(1);
    const [first, target] = spy.mock.calls[0] as unknown as [Record<string, unknown>, string];
    expect(target).toBe("*");
    expect(first).toMatchObject({ type: "khatwa.preview.render", v: 1, seq: 1, theme: "light", page: "landing", brand });
    rerender(<PreviewFrame {...base} theme="dark" />);
    rerender(<PreviewFrame {...base} theme="dark" page="staff" />); // two quick changes: one render
    act(() => { vi.advanceTimersByTime(RENDER_DEBOUNCE_MS); });
    expect(spy).toHaveBeenCalledTimes(2);
    expect(spy.mock.calls[1]?.[0]).toMatchObject({ seq: 2, theme: "dark", page: "staff" });
  });

  it("sends the latest render again when the frame says ready (also after a reload)", () => {
    render(<PreviewFrame {...base} />);
    act(() => { vi.advanceTimersByTime(RENDER_DEBOUNCE_MS); });
    const spy = vi.spyOn(frameOf().contentWindow as Window, "postMessage");
    post(frameOf().contentWindow, msg("ready", { pages: ["landing", "student", "staff"] }));
    expect(spy).toHaveBeenCalledTimes(1);
    expect(spy.mock.calls[0]?.[0]).toMatchObject({ type: "khatwa.preview.render", seq: 1 });
  });

  it("ignores a message from another source, from another version, or of an unknown type", () => {
    const onProblems = vi.fn();
    render(<PreviewFrame {...base} onProblems={onProblems} />);
    const problems = [{ path: "colors.primary", message: "Not a colour." }];
    post(window, msg("error", { seq: 1, problems })); // not from the frame
    post(null, msg("error", { seq: 1, problems }));
    post(frameOf().contentWindow, msg("error", { seq: 1, problems }, 2)); // v 2
    post(frameOf().contentWindow, { ...msg("error", { seq: 1, problems }), v: "1" });
    post(frameOf().contentWindow, msg("surprise", { seq: 1 }));
    post(frameOf().contentWindow, "khatwa.preview.error");
    post(frameOf().contentWindow, msg("error", { seq: "1", problems }));
    expect(onProblems).not.toHaveBeenCalled();
    post(frameOf().contentWindow, msg("error", { seq: 1, problems })); // the real one
    expect(onProblems).toHaveBeenCalledWith(problems);
  });

  it("drops an answer to an older render than one already answered", () => {
    const onProblems = vi.fn();
    render(<PreviewFrame {...base} onProblems={onProblems} />);
    post(frameOf().contentWindow, msg("rendered", { seq: 5 }));
    expect(onProblems).toHaveBeenLastCalledWith([]);
    onProblems.mockClear();
    post(frameOf().contentWindow, msg("error", { seq: 3, problems: [{ path: "colors.primary", message: "Old." }] })); // stale
    post(frameOf().contentWindow, msg("size", { seq: 3, height: 1000 }));
    expect(onProblems).not.toHaveBeenCalled();
    expect(frameOf().style.height).toBe("640px");
    post(frameOf().contentWindow, msg("size", { seq: 5, height: 1000 })); // the same seq as the last answer still counts
    expect(frameOf().style.height).toBe("1000px");
  });

  it("clamps the height the frame asks for", () => {
    render(<PreviewFrame {...base} />);
    post(frameOf().contentWindow, msg("size", { seq: 1, height: 1_000_000 }));
    expect(frameOf().style.height).toBe(`${MAX_HEIGHT}px`);
    post(frameOf().contentWindow, msg("size", { seq: 2, height: 3 }));
    expect(frameOf().style.height).toBe(`${MIN_HEIGHT}px`);
    expect(clampHeight(Number.MAX_SAFE_INTEGER)).toBe(MAX_HEIGHT);
  });

  it("reads only well-formed messages from its own frame", () => {
    const frame = {} as Window;
    expect(readFrameMessage({ source: frame, data: msg("ready") }, frame)).toEqual({ kind: "ready" });
    expect(readFrameMessage({ source: frame, data: msg("ready") }, null)).toBeNull();
    expect(readFrameMessage({ source: {}, data: msg("ready") }, frame)).toBeNull();
    expect(readFrameMessage({ source: frame, data: msg("size", { seq: 1, height: Infinity }) }, frame)).toBeNull();
    expect(fieldOfProblem("colors.primary")).toBe("color_primary");
    expect(fieldOfProblem("$.colors.accent")).toBe("color_accent");
    expect(fieldOfProblem("nothing.known")).toBeNull();
  });
});

describe("the preview with its controls", () => {
  it("has a device toggle, light and dark, the three pages and a full-screen dialog; each frame is sandboxed", async () => {
    const { default: userEvent } = await import("@testing-library/user-event");
    const user = userEvent.setup();
    render(<PlatformPreview src="/preview/v1.3.0/" brand={brand} assets={{}} title="Preview" />);
    expect(screen.getByRole("button", { name: "Landing" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Student" }));
    expect(screen.getByRole("button", { name: "Student" })).toHaveAttribute("aria-pressed", "true");
    await user.click(screen.getByRole("button", { name: "Phone (390)" }));
    expect(frameOf().style.width).toBe("390px");
    await user.click(screen.getByRole("button", { name: /Dark/ }));
    await user.click(screen.getByRole("button", { name: /Full screen/ }));
    const frames = screen.getAllByTitle(/Preview/);
    expect(frames).toHaveLength(2);
    for (const frame of frames) expect(frame.getAttribute("sandbox")).toBe("allow-scripts");
  });
});

describe("brand.json is built in the browser exactly as the server builds it", () => {
  for (const [label, sample] of Object.entries(parity)) {
    it(label, () => {
      const built = buildBrandJson(sample.slug, sample.values as Record<BrandField, string>, sample.names);
      expect(JSON.parse(JSON.stringify(built))).toEqual(sample.brand);
    });
  }
});

describe("the reasons", () => {
  it("every fixed code of the server has a sentence", async () => {
    const { readFileSync } = await import("node:fs");
    const { resolve } = await import("node:path");
    const source = readFileSync(resolve(process.cwd(), "../backend/releases/preview.py"), "utf8");
    const block = source.slice(source.indexOf("CODES = ("), source.indexOf("class Refusal"));
    const codes = [...block.matchAll(/^\s+"([a-z_]+)",/gm)].map((match) => match[1] ?? "");
    expect(codes.length).toBeGreaterThan(15);
    for (const code of [...codes, "none", "pending"]) expect(PREVIEW_REASONS[code], code).toBeTruthy();
  });
});
