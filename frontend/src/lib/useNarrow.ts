import { useSyncExternalStore } from "react";

/** Tailwind's `md` breakpoint (px): the window width from which the panel lays pages out for a desktop. */
export const MD = 768;

/**
 * Whether the window is narrower than `md` (a phone). For a layout CSS alone cannot change, such as the order of a
 * table's columns; a page that can use `md:` classes should. Without matchMedia (a test window) it is false.
 */
export function useNarrow(): boolean {
  return useSyncExternalStore(
    (notify) => {
      const query = window.matchMedia?.(`(max-width: ${MD - 1}px)`);
      query?.addEventListener("change", notify);
      return () => query?.removeEventListener("change", notify);
    },
    () => window.matchMedia?.(`(max-width: ${MD - 1}px)`).matches ?? false,
    () => false,
  );
}
