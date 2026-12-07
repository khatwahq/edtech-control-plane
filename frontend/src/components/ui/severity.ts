export type Severity = "critical" | "warning" | "info";

/**
 * The severity look, one place for every page (docs/BRAND.md, "Severity"): critical a solid red, warning a solid amber
 * with dark text and a darker amber edge, info the CRM's soft blue. Text on each fill passes 4.5:1
 * (styles/contrast.test.ts).
 */
export const SEVERITY_LOOK: Record<Severity, { pill: string; dot: string; label: string }> = {
  critical: {
    pill: "border-severity-critical bg-severity-critical text-severity-critical-foreground",
    dot: "bg-severity-critical-foreground",
    label: "Critical",
  },
  warning: {
    pill: "border-severity-warning-edge bg-severity-warning text-severity-warning-foreground",
    dot: "bg-severity-warning-foreground",
    label: "Warning",
  },
  info: { pill: "border-blue-200 bg-blue-50 text-blue-700", dot: "bg-blue-400", label: "Info" },
};
