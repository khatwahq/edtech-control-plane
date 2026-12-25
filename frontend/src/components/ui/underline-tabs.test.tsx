import { act, render, screen } from "@testing-library/react";

import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "./underline-tabs";

/** The row is 300 px wide; each tab's place is given, moved by how far the row is scrolled. */
function place(row: HTMLElement, left: () => number) {
  row.getBoundingClientRect = () => ({ left: 0, right: 300 }) as DOMRect;
  screen.getByRole("tab", { name: /Activity/ }).getBoundingClientRect = () => ({ left: left() - row.scrollLeft, right: left() + 80 - row.scrollLeft }) as DOMRect;
}

describe("UnderlineTabs", () => {
  const original = globalThis.ResizeObserver;
  afterEach(() => { globalThis.ResizeObserver = original; });

  it.each([["at the end of the row", 400, 180], ["at the end of a right-to-left row", -250, -250], ["already in view", 100, 0]])("a row that grows late keeps the current tab in view: %s", (_name, left, scrolled) => {
    let resized = () => {};
    const seen: Element[] = [];
    globalThis.ResizeObserver = class {
      constructor(callback: () => void) { resized = callback; }
      observe(element: Element) { seen.push(element); }
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
    render(<UnderlineTabs value="activity"><UnderlineTabsList><UnderlineTab value="money" count={2}>Money</UnderlineTab><UnderlineTab value="activity">Activity</UnderlineTab></UnderlineTabsList></UnderlineTabs>);
    const row = screen.getByRole("tablist");
    expect(seen).toEqual([row, ...screen.getAllByRole("tab")]);
    place(row, () => left);
    act(() => resized());
    expect(row.scrollLeft).toBe(scrolled);
  });
});
