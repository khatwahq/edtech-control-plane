# Brand and design system (control plane UI)

The control plane uses the Deal CRM design system with the Khatwa logo palette (DECISIONS.md, entry 24). Light mode
only; no dark mode and no RTL mode yet.

## Style match with the Deal CRM

**The colours differ from the CRM on purpose; everything else matches.** Layout, spacing, type, radii, shadows,
components (sidebar, header, page banner, status pills, tables with column drag handles, filter drawer, sheets, modals,
role modal, date and range pickers, toasts, empty and loading states) and the colons after form labels are the CRM's,
measured against the CRM running locally (`visual-acceptance/`, kept out of git). The CRM's purple is replaced by the
Khatwa logo palette below; the status colours (green, amber, red, blue and the CRM card tints) are the CRM's,
unchanged.

The other deliberate differences are listed in PHASES.md ("From: PR #21 rework"): no export controls (decision 22), the
audit page's read-only and integrity notice and its non-clickable cards, and what the CSP requires.

## Product label

The in-app label "Khatwa Control" is only **proposed**: its trademark and domain check is not done. It is written in
one place, the `PRODUCT_LABEL` constant in `frontend/src/lib/brand.ts`. The page `<title>` stays "Control Plane".

## Palette tokens

Declared once in `frontend/src/index.css` (`@theme static`, so the charts can read them at runtime through
`lib/themeColor.ts`). Components use token names; `styles/noColourValues.test.ts` fails the build on a hex, `rgb()` or
`hsl()` value in shipped TypeScript.

| Token | Value | Usage |
| --- | --- | --- |
| `primary` (also `ring`, `chart-1`) | #4F46E5 | Buttons, active tab pill, active sidebar item, links, focus ring, text selection, primary badges, checkbox and radio accent, chart series 1 |
| `primary-strong` | #433BC3 | Hover and pressed state of primary buttons and badges, active pill count (derived from primary) |
| `ink` (also `foreground`, `primaryColor`) | #111827 | Dark text and headings |
| `brand-light` (also `chart-2`) | #A5B4FC | Secondary chart series, gradient middle, soft tags. **Decorative only, never text** (1.99:1 on white) |
| `brand-soft` (also `accent`) | #F5F5FF | Soft background, light surfaces, active sidebar item and menu hover |

Page banner: `bg-gradient-to-r from-primary via-brand-light to-brand-soft`, the CRM's direction, size and radius.
Like the CRM's, it has a picture set into its bottom right corner: a campus where the CRM shows a city skyline.
Every page uses this one banner, 128 px tall (`h-32`, `rounded-[20px]`, `text-3xl` title) with the building image, the
Operations pages included. A compact variant without the picture (#39) was rejected on review and removed (owner,
2026-12-07: "the ORIGINAL large page header back"); `<PageHeader>` has no variants.

Pages sit in the CRM's `container` (`container min-w-0`: full width, 1rem padding at the sides, no max width; see
`index.css`), so no card runs to the screen edge.

## Severity

Alert severity has its own tokens (owner, 2026-12-07: "Warning = amber/yellow, Critical = red, clearly distinct"),
used by `components/ui/severity-badge.tsx` on the alerts page, the fleet table's "Worst alert" column, the server
page's header, its value badges and its tab dots. They are **solid fills**, so the text is measured against the badge's
own fill and the badge reads the same on a dark surface (dark mode is a later PR, PHASES.md).

| Token | Value | Usage | Checked pairs |
| --- | --- | --- | --- |
| `severity-critical` | #DC2626 | critical badge fill and edge, critical tab dot | white text on it 4.83:1; on white 4.83:1; on ink 3.67:1 |
| `severity-critical-foreground` | #FFFFFF | critical badge text | (above) |
| `severity-warning` | #F59E0B | warning badge fill, warning tab dot | ink text on it 8.26:1; on ink 8.26:1 |
| `severity-warning-foreground` | `ink` | warning badge text | (above) |
| `severity-warning-edge` | #B45309 | warning badge and dot edge, so the amber fill (2.15:1 on white) has a visible boundary | on white 5.02:1 |

"Ink" (#111827) stands in for a dark surface in `styles/contrast.test.ts`. Healthy, stale and muted badges keep the
CRM's soft notice colours.

## Contrast

`frontend/src/styles/contrast.test.ts` declares every foreground/background pair the UI uses and fails the build if one
drops under WCAG 2.2 AA (text 4.5:1, UI boundaries 3:1), if a colour token is in no pair, or if an exempt colour is
used for text or a control boundary. Main results with the Khatwa palette:

| Use | Pair | Ratio |
| --- | --- | --- |
| links, selected text, focus ring | `primary` on white | 6.29:1 |
| active sidebar item | `primary` on `brand-soft` | 5.80:1 |
| primary button | `primary-foreground` on `primary` | 6.02:1 |
| primary button, hover | `primary-foreground` on `primary-strong` | 7.59:1 |
| headings and body | `ink` on white | 17.74:1 |
| text on the soft surface | `ink` on `brand-soft` | 16.38:1 |

### Remaining CRM pins (accepted by Moataz)

These CRM values are under the minimum and are kept because the panel copies the CRM. Each is pinned at its own ratio,
so a further drop still fails. The palette change removed no pin, because none of them involves a palette colour; the
orange activity-card pin was removed earlier, when it passed (4.70:1) with the CRM's real palette.

| Pin | Pair | Ratio | Minimum |
| --- | --- | --- | --- |
| C1 | `muted-foreground` on `muted` (CRM muted text) | 4.35:1 | 4.5 |
| C2 | white on `destructive`, and on the destructive badge's hover (CRM red) | 3.61:1, 2.87:1 | 4.5 |
| C3 | `input` border on white (CRM input border; the focus border is `primary`, 6.29:1) | 1.26:1 | 3 |
| C4 | emerald-600 on emerald-50 (CRM activity card, audit success label) | 3.58:1 | 4.5 |
