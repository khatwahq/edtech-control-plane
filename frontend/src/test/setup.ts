import "@testing-library/jest-dom/vitest";

import { cleanup, configure } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { resetQueryWriter } from "@/lib/useUrlFilters";

// The first findBy of a file also waits for the page's own code to load: more than the default second on a busy machine.
// Under the 15 s of a test (vite.config.ts), so a thing that never comes still fails with its own message.
configure({ asyncUtilTimeout: 5000 });

// jsdom lacks the pointer-capture and scrolling methods Radix Select calls; no-ops are enough for keyboard and click tests.
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.releasePointerCapture ??= () => undefined;
Element.prototype.scrollIntoView ??= () => undefined;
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
