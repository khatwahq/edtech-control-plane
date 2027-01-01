import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { resetQueryWriter } from "@/lib/useUrlFilters";

// jsdom lacks the pointer-capture and scrolling methods Radix Select calls; no-ops are enough for keyboard and click tests.
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.releasePointerCapture ??= () => undefined;
// current Chrome answers with a promise: an effect that returns the call would hand it to React as its cleanup
Element.prototype.scrollIntoView ??= () => Promise.resolve() as unknown as void;
// Radix Switch and Checkbox measure themselves; jsdom has no layout, so an observer that never fires is enough.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

afterEach(() => {
  cleanup();
  // the language and theme the shell put on <html> (src/i18n) belong to one test
  document.documentElement.removeAttribute("dir");
  document.documentElement.lang = "en";
  document.documentElement.classList.remove("dark");
  resetQueryWriter(); // the URL-filter writer's state is per module, not per test (lib/useUrlFilters.ts)
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
