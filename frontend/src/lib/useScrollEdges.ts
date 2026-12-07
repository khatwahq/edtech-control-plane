import { useCallback, useRef, useState } from "react";

/** Which sides of a horizontally scrollable box hide content: columns to the left, to the right. */
export interface ScrollEdges {
  left: boolean;
  right: boolean;
}

const NONE: ScrollEdges = { left: false, right: false };

/** Whether `element` has content hidden on either side (a pixel of slack for rounding). */
export function scrollEdges(element: HTMLElement): ScrollEdges {
  const hidden = element.scrollWidth - element.clientWidth;
  if (hidden <= 1) return NONE;
  const offset = Math.abs(element.scrollLeft);
  return { left: offset > 1, right: offset < hidden - 1 };
}

/**
 * Follows a horizontally scrollable box, so the page can show that columns are hidden on either side (the fades of
 * `.scroll-x-frame`). Returned as a callback ref, so it attaches whenever the box mounts; it re-reads on scroll and
 * whenever the box or its content changes size.
 */
export function useScrollEdges<T extends HTMLElement>() {
  const [edges, setEdges] = useState<ScrollEdges>(NONE);
  const cleanup = useRef<(() => void) | null>(null);
  const ref = useCallback((element: T | null) => {
    cleanup.current?.();
    cleanup.current = null;
    if (!element) return;
    const update = () => {
      const next = scrollEdges(element);
      setEdges((current) => (current.left === next.left && current.right === next.right ? current : next));
    };
    update();
    element.addEventListener("scroll", update, { passive: true });
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    observer?.observe(element);
    if (element.firstElementChild) observer?.observe(element.firstElementChild);
    cleanup.current = () => {
      element.removeEventListener("scroll", update);
      observer?.disconnect();
    };
  }, []);
  return [ref, edges] as const;
}

/** The data attributes `.scroll-x-frame` draws its fades from. */
export function edgeAttributes(edges: ScrollEdges) {
  return { "data-more-left": edges.left || undefined, "data-more-right": edges.right || undefined };
}
