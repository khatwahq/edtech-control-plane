import { act, render, screen } from "@testing-library/react";

import { edgeAttributes, scrollEdges, useScrollEdges } from "./useScrollEdges";

function box(scrollWidth: number, clientWidth: number, scrollLeft = 0) {
  const element = document.createElement("div");
  Object.defineProperty(element, "scrollWidth", { configurable: true, value: scrollWidth });
  Object.defineProperty(element, "clientWidth", { configurable: true, value: clientWidth });
  element.scrollLeft = scrollLeft;
  return element;
}

describe("scrollEdges", () => {
  it("marks no side when the content fits, or overflows by a rounding pixel", () => {
    expect(scrollEdges(box(800, 800))).toEqual({ left: false, right: false });
    expect(scrollEdges(box(801, 800))).toEqual({ left: false, right: false });
  });

  it("marks the right at the start, both in the middle, the left at the end", () => {
    expect(scrollEdges(box(1400, 1000, 0))).toEqual({ left: false, right: true });
    expect(scrollEdges(box(1400, 1000, 200))).toEqual({ left: true, right: true });
    expect(scrollEdges(box(1400, 1000, 400))).toEqual({ left: true, right: false });
  });

  it("reads a right-to-left box, whose scroll offset is negative, the same way", () => {
    expect(scrollEdges(box(1400, 1000, -200))).toEqual({ left: true, right: true });
  });
});

describe("edgeAttributes", () => {
  it("sets an attribute per hidden side and leaves the other out", () => {
    expect(edgeAttributes({ left: false, right: true })).toEqual({ "data-more-left": undefined, "data-more-right": true });
  });
});

function Probe() {
  const [ref, edges] = useScrollEdges<HTMLDivElement>();
  return <div ref={ref} data-testid="box" {...edgeAttributes(edges)} />;
}

function TableProbe() {
  const [ref] = useScrollEdges<HTMLDivElement>();
  return (
    <div ref={ref} data-testid="scroller">
      <div className="relative w-full">
        <table data-testid="table"><tbody><tr><td>cell</td></tr></tbody></table>
      </div>
    </div>
  );
}

describe("useScrollEdges", () => {
  it("re-reads on scroll and when the box is resized, and stops listening once unmounted", () => {
    const observed: Element[] = [];
    let resized: (() => void) | undefined;
    let disconnected = false;
    const original = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      constructor(callback: () => void) { resized = callback; }
      observe(element: Element) { observed.push(element); }
      unobserve() {}
      disconnect() { disconnected = true; }
    } as unknown as typeof ResizeObserver;
    try {
      const { unmount } = render(<Probe />);
      const element = screen.getByTestId("box");
      expect(observed).toEqual([element]);
      expect(element).not.toHaveAttribute("data-more-right");
      Object.defineProperty(element, "scrollWidth", { configurable: true, value: 1400 });
      Object.defineProperty(element, "clientWidth", { configurable: true, value: 1000 });
      act(() => resized!());
      expect(element).toHaveAttribute("data-more-right", "true");
      element.scrollLeft = 400;
      act(() => { element.dispatchEvent(new Event("scroll")); });
      expect(element).toHaveAttribute("data-more-left", "true");
      expect(element).not.toHaveAttribute("data-more-right");
      unmount();
      expect(disconnected).toBe(true);
    } finally {
      globalThis.ResizeObserver = original;
    }
  });

  it("watches the table itself, not its full-width wrapper, so column changes re-read the edges", () => {
    const observed: Element[] = [];
    const original = globalThis.ResizeObserver;
    globalThis.ResizeObserver = class {
      observe(element: Element) { observed.push(element); }
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
    try {
      render(<TableProbe />);
      expect(observed).toEqual([screen.getByTestId("scroller"), screen.getByTestId("table")]);
    } finally {
      globalThis.ResizeObserver = original;
    }
  });
});
