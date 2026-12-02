import type { CSSProperties } from "react";
import { Toaster as SonnerToaster } from "sonner";

// Sonner's own palette is replaced by the brand tokens. Every type keeps its icon and its text, so no toast relies on colour.
const toastTokens = {
  "--normal-bg": "var(--color-surface)",
  "--normal-text": "var(--color-ink)",
  "--normal-border": "var(--color-border-input)",
  "--success-bg": "var(--color-success-soft)",
  "--success-text": "var(--color-success)",
  "--success-border": "var(--color-success)",
  "--warning-bg": "var(--color-warning-soft)",
  "--warning-text": "var(--color-warning)",
  "--warning-border": "var(--color-warning)",
  "--error-bg": "var(--color-error-soft)",
  "--error-text": "var(--color-error)",
  "--error-border": "var(--color-error)",
  "--info-bg": "var(--color-info-soft)",
  "--info-text": "var(--color-info)",
  "--info-border": "var(--color-info)",
  "--border-radius": "var(--radius-card)",
} as CSSProperties;

/** Mounted once in App. The one toast library of the app (ARCHITECTURE.md §8): call `toast` from "sonner". */
export function Toaster() {
  return <SonnerToaster position="top-right" richColors closeButton duration={6000} style={toastTokens} />;
}
