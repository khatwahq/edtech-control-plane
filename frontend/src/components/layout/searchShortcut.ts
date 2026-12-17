/** ⌘K on a Mac, Ctrl K elsewhere: what the search pill and the shortcut say. */
export function searchShortcut(): string {
  return typeof navigator !== "undefined" && /mac|iphone|ipad/i.test(navigator.platform ?? "") ? "⌘K" : "Ctrl K";
}
