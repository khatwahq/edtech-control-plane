import { useCallback, useEffect, useRef, useState } from "react";

/** Typing in a field, or holding a modifier, is never a list shortcut. */
export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || /^(input|textarea|select)$/i.test(target.tagName) || target.closest("[role=dialog],[role=menu],[role=listbox]") !== null;
}

/**
 * Keyboard for a list of rows: J (or the down arrow) and K (or the up arrow) move, Enter opens the row in focus. Rows are
 * wired with `rowProps(index)`; `active` is the row in focus (-1 before the first key). It listens on the window, and
 * stands aside while someone types in a field, has a dialog or menu open, or holds Ctrl, Alt or the Command key.
 */
export function useListKeys({ count, onOpen, enabled = true, selected, onSelect }: {
  count: number; onOpen?: (index: number) => void; enabled?: boolean;
  /** Controlled mode: the row in focus is the caller's (say, tracked by a stable key); a move is reported to `onSelect`. */
  selected?: number; onSelect?: (index: number) => void;
}) {
  const [inner, setInner] = useState(-1);
  const active = selected ?? inner;
  const activeRef = useRef(active);
  activeRef.current = active;
  const setActive = useCallback((next: number | ((current: number) => number)) => {
    const value = typeof next === "function" ? next(activeRef.current) : next;
    activeRef.current = value; // two quick keys before a render still add up
    if (onSelect) onSelect(value);
    else setInner(value);
  }, [onSelect]);
  const rows = useRef(new Map<number, HTMLElement>());

  useEffect(() => {
    if (!enabled) return;
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || isTypingTarget(event.target)) return;
      const key = event.key.toLowerCase();
      if (event.shiftKey && key.length === 1) return; // a capital letter is not the shortcut
      if (count === 0) return;
      if (key === "j" || key === "arrowdown") {
        event.preventDefault();
        setActive((current) => Math.min(count - 1, current + 1));
      } else if (key === "k" || key === "arrowup") {
        event.preventDefault();
        setActive((current) => Math.max(0, current - 1));
      } else if (key === "enter" && activeRef.current >= 0 && activeRef.current < count && !(event.target instanceof HTMLButtonElement || event.target instanceof HTMLAnchorElement)) {
        event.preventDefault();
        onOpen?.(activeRef.current);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [count, enabled, onOpen, setActive]);

  useEffect(() => {
    rows.current.get(active)?.scrollIntoView?.({ block: "nearest" });
  }, [active]);

  const rowProps = useCallback((index: number) => ({
    selected: index === active,
    rowRef: (element: HTMLElement | null) => {
      if (element) rows.current.set(index, element);
      else rows.current.delete(index);
    },
    onActivate: () => setActive(index),
  }), [active, setActive]);

  return { active, setActive, rowProps };
}
