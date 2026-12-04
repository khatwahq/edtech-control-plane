import { useCallback, useRef } from "react";

/**
 * The CRM's grab-scroll (hooks/useGrabScroll.ts): drag a table body with the mouse to scroll it, with the grab and
 * grabbing cursors. Returned as a callback ref, so it attaches whenever the table mounts (it is not there while a list
 * loads). The cursor is set through the CSSOM, which the CSP allows (no style attribute in the markup).
 */
export function useGrabScroll<T extends HTMLElement>() {
  const cleanup = useRef<(() => void) | null>(null);
  return useCallback((element: T | null) => {
    cleanup.current?.();
    cleanup.current = null;
    if (!element) return;
    let isGrabbing = false;
    let startX = 0, startY = 0, scrollLeft = 0, scrollTop = 0;
    const release = () => {
      isGrabbing = false;
      element.style.cursor = "grab";
      element.style.userSelect = "";
    };
    const down = (event: MouseEvent) => {
      if (event.button !== 0) return;
      isGrabbing = true;
      element.style.cursor = "grabbing";
      element.style.userSelect = "none";
      startX = event.pageX - element.offsetLeft;
      startY = event.pageY - element.offsetTop;
      scrollLeft = element.scrollLeft;
      scrollTop = element.scrollTop;
    };
    const move = (event: MouseEvent) => {
      if (!isGrabbing) return;
      event.preventDefault();
      element.scrollLeft = scrollLeft - (event.pageX - element.offsetLeft - startX) * 1.5;
      element.scrollTop = scrollTop - (event.pageY - element.offsetTop - startY) * 1.5;
    };
    element.style.cursor = "grab";
    element.addEventListener("mousedown", down);
    window.addEventListener("mouseup", release);
    window.addEventListener("mousemove", move);
    element.addEventListener("mouseleave", release);
    cleanup.current = () => {
      element.style.cursor = "";
      element.style.userSelect = "";
      element.removeEventListener("mousedown", down);
      window.removeEventListener("mouseup", release);
      window.removeEventListener("mousemove", move);
      element.removeEventListener("mouseleave", release);
    };
  }, []);
}
