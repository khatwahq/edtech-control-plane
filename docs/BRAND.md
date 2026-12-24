# Brand and design system (control plane UI)

The control plane uses the Deal CRM design system with the Khatwa brand (DECISIONS.md, entry 24; brand-v1 below
replaced the first palette). Light and dark themes; Arabic (RTL) and English.

## Brand v1 (Electric Blue)

Monochrome first; **Electric Blue #1476EF is the only accent**. Carbon #101217 is the ink and the primary button, Paper
#F4F5F7 the page background, Surface #FFFFFF the panel. Fonts are Geist and Alexandria; Arabic is never letter-spaced.

- **Logo.** The wordmark (the K and "khatwa") in the expanded sidebar and on the sign-in panel; the k symbol alone for a
  collapsed sidebar, a narrow header, the favicon (`frontend/public/favicon.svg`, the blue app icon) and the PWA icons
  (`icon-192.png`, `icon-512.png`, `apple-touch-icon.png`, `manifest.webmanifest`). Every in-app use goes through
  `components/brand/BrandMark.tsx`, the one place. Carbon files in light, white files in dark mode and on a coloured
  panel, chosen by the theme (never a CSS filter). The files are in `frontend/src/assets/brand/`.
- **Blue is text only where it passes AA.** The raw blue is 4.31:1 on white and 3.95:1 on Paper, so it is a non-text
  colour: focus ring, progress, dots, chart series, borders. Blue text (links, the selected nav entry, icons beside text)
  uses `primary-text` (#1164CB: 5.66:1 on white, 5.19:1 on Paper). A fill that carries white text uses
  `primary-strong` (the same #1164CB). `contrast.test.ts` fails on a `text-primary` class in shipped code.
- **Primary buttons stay Carbon** (`action`).
- **Mail.** `core/email.py`: Carbon text and buttons, Paper behind a white card. Staff mail carries the wordmark as PNG
  attached inside the mail (`backend/core/email_assets/`, made from the SVGs because mail clients block SVG; Carbon on
  its own white plate, white for dark mode), so nothing depends on reaching the panel. It loads Alexandria, IBM Plex Sans Arabic and Geist from Google Fonts where the
  client allows. Both footers sign "Powered by Khatwa" (Arabic: "بدعم من خطوة"), monochrome. A document issued for a
  client is monochrome, names its sender in text and fetches nothing.
- The tagline ("Always a step ahead." / "دايمًا سابق بخطوة") is for marketing. The panel shows no tagline beyond the
  existing welcome text.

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
| `primary` (also `ring`, `chart-1`) | #1476EF (dark #3D8EF5) | Non-text blue: focus ring, progress segments, dots, checkbox and radio accent, chart series 1. **Never text** (4.31:1 on white) |
| `primary-strong` | #1164CB | The primary mixed with 15% black: fills under white text (default badge, selected tab and day, text selection), pressed state, active pill count |
| `primary-text` | #1164CB (dark #3D8EF5) | Blue as text: links, the selected nav entry, icons beside text |
| `ink` (also `foreground`, `primaryColor`, `t1`) | #101217 (Carbon) | Dark text and headings |
| `carbon` | #101217 | The sign-in panel; the same in both themes |
| `action` | #101217 | The primary button (inverted in dark) |
| `canvas` | #F4F5F7 (Paper) | The page background |
| `brand-light` (also `chart-2`) | #95C1F8 | Secondary chart series, soft tags. **Decorative only, never text** |
| `brand-soft` (also `accent`) | #F1F7FE | Selected row and active sidebar tint, menu hover |
| `avatar` / `avatar-foreground` | #D6E6FC / #0A3D80 | Avatar initials (8.32:1) |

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

"Ink" (#101217) stands in for a dark surface in `styles/contrast.test.ts`. Healthy, stale and muted badges keep the
CRM's soft notice colours.

## Contrast

`frontend/src/styles/contrast.test.ts` declares every foreground/background pair the UI uses and fails the build if one
drops under WCAG 2.2 AA (text 4.5:1, UI boundaries 3:1), if a colour token is in no pair, or if an exempt colour is
used for text or a control boundary. Main results with the Khatwa palette:

| Use | Pair | Ratio |
| --- | --- | --- |
| links | `primary-text` on white | 5.66:1 |
| links on Paper | `primary-text` on `canvas` | 5.19:1 |
| active sidebar item | `primary-text` on `brand-soft` | 5.25:1 |
| focus ring, progress, dots (non-text, 3:1) | `primary` on white / on Paper | 4.31:1 / 3.95:1 |
| blue fills under white text | `primary-foreground` on `primary-strong` | 5.33:1 (white: 5.66:1) |
| primary button | `action-foreground` on `action` | 18.73:1 |
| sign-in panel | white on `carbon` | 18.73:1 |
| headings and body | `ink` on white / on Paper | 18.73:1 / 17.17:1 |
| text on the soft surface | `ink` on `brand-soft` | 17.37:1 |
| dark theme: links, focus ring | `primary-text` / `primary` on the panel #151518 | 5.54:1 |
| dark theme: links on the page, soft fill, selected nav | on #0E0E10 / #1C1C20 / #1F1F24 | 5.86:1 / 5.17:1 / 4.99:1 |

### Remaining CRM pins (accepted by Moataz)

These CRM values are under the minimum and are kept because the panel copies the CRM. Each is pinned at its own ratio,
so a further drop still fails. The palette change removed no pin, because none of them involves a palette colour; the
orange activity-card pin was removed earlier, when it passed (4.70:1) with the CRM's real palette.

| Pin | Pair | Ratio | Minimum |
| --- | --- | --- | --- |
| C1 | `muted-foreground` on `muted` (CRM muted text) | 4.35:1 | 4.5 |
| C2 | white on `destructive`, and on the destructive badge's hover (CRM red) | 3.61:1, 2.87:1 | 4.5 |
| C3 | `input` border on white (CRM input border; the focus border is `primary`, 4.31:1) | 1.26:1 | 3 |
| C4 | emerald-600 on emerald-50 (CRM activity card, audit success label) | 3.58:1 | 4.5 |
