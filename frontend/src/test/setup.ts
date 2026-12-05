import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { resetQueryWriter } from "@/lib/useUrlFilters";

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
  resetQueryWriter(); // the URL-filter writer's state is per module, not per test (lib/useUrlFilters.ts)
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
