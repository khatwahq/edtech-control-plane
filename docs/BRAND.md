# Brand design tokens (control plane UI)

Status: implementation of the Khatwa | خطوة brand guide v0.1, which is **proposed and not yet approved**. The control
plane is an internal operations UI: neutral surfaces, indigo for actions, semantic colours for alerts. Light mode
only. There is no dark mode and no RTL mode yet.

The tokens are CSS variables declared once in `frontend/src/index.css` (`@theme`) and exposed as Tailwind utilities
(`bg-primary`, `text-ink`, `rounded-control`, `text-label`, ...). Components use token names, never a raw colour.

## Product label

The in-app label "Khatwa Control" is only **proposed**: its trademark and domain check is not done. It is written in
one place, the `PRODUCT_LABEL` constant in `frontend/src/lib/brand.ts`, and every screen reads it from there. Renaming
is a one-line change. The page `<title>` stays the neutral "Control Plane", so the label is not duplicated.

## Colour tokens

| Token | Value | Usage |
| --- | --- | --- |
| `primary` | #4F46E5 | Buttons, links, selected states, focus ring |
| `primary-hover`, `primary-active` | #4338CA, #3730A3 | Hover and pressed states of primary actions |
| `on-primary` | #FFFFFF | Text on primary and error fills |
| `ink` | #111827 | Headings, body text, dark surfaces |
| `surface` | #FFFFFF | Cards, header, sidebar, inputs |
| `surface-soft` | #F5F5FF | Page background, hover background, selected navigation entry |
| `ink-muted` | #64748B | Secondary text, **on white only** (4.76:1) |
| `ink-muted-on-soft` | #475569 | Secondary text on the soft surface (7.00:1) |
| `lavender` | #A5B4FC | **Decorative only. Never text.** (1.99:1 on white) |
| `border` | #E2E8F0 | Dividers and card edges only (1.23:1 on white) |
| `border-input` | #64748B | Outline of inputs and secondary buttons and other UI boundaries |
| `success`, `success-soft` | #15803D, #F0FDF4 | Success text, icon, notice |
| `warning`, `warning-soft` | #B45309, #FFFBEB | Warning text, icon, notice |
| `error`, `error-hover`, `error-soft` | #B91C1C, #991B1B, #FEF2F2 | Error text, danger button, form error |
| `info`, `info-soft` | #0369A1, #F0F9FF | Info text, icon, notice (pending approval) |

### Choices that were computed, not guessed

- **Input outline.** A UI boundary needs at least 3:1 against its background. Over the slate scale, #94A3B8 (slate 400)
  gives 2.56:1 and fails; #64748B (slate 500) gives 4.76:1 on white and 4.39:1 on the soft surface and is the lightest
  slate value that passes both. That is `border-input`. `border` (#E2E8F0, 1.23:1) is for dividers only.
- **Muted text.** #64748B on #F5F5FF is 4.39:1, below WCAG AA (4.5:1). It is used on white only; on the soft surface
  use `ink-muted-on-soft` (#475569, 7.00:1). The empty-state and spinner icons are graphics, so 3:1 applies and
  #64748B passes on the soft surface.
- **Info colour.** The proposed #1D4ED8 is too close to the indigo primary. #0369A1 (sky) is a clearly different hue
  and gives 5.93:1 on white.

## Contrast (computed)

WCAG 2.x relative luminance. Text needs 4.5:1; large text and UI boundaries need 3:1. Every pair below is declared in
`frontend/src/styles/contrast.test.ts`, which fails the build if one drops under its minimum, if a colour token is in
no pair, or if an exempt colour (`border`, `lavender`) is used for text or a control boundary.

| Use | Foreground on background | Minimum | Ratio |
| --- | --- | --- | --- |
| body and headings on white | `ink` #111827 on `surface` #FFFFFF | text 4.5 | 17.74:1 |
| body and headings on the soft surface | `ink` #111827 on `surface-soft` #F5F5FF | text 4.5 | 16.38:1 |
| QR code (white tile) | `ink` #111827 on `white` #FFFFFF | text 4.5 | 17.74:1 |
| notice text | `ink` #111827 on `info-soft` #F0F9FF | text 4.5 | 16.64:1 |
| muted text and placeholders, on white only | `ink-muted` #64748B on `surface` #FFFFFF | text 4.5 | 4.76:1 |
| muted text on the soft surface | `ink-muted-on-soft` #475569 on `surface-soft` #F5F5FF | text 4.5 | 7.00:1 |
| muted text where the surface is unknown | `ink-muted-on-soft` #475569 on `surface` #FFFFFF | text 4.5 | 7.58:1 |
| links and selected text on white | `primary` #4F46E5 on `surface` #FFFFFF | text 4.5 | 6.29:1 |
| selected navigation entry | `primary` #4F46E5 on `surface-soft` #F5F5FF | text 4.5 | 5.80:1 |
| primary button | `on-primary` #FFFFFF on `primary` #4F46E5 | text 4.5 | 6.29:1 |
| primary button, hover | `on-primary` #FFFFFF on `primary-hover` #4338CA | text 4.5 | 7.90:1 |
| primary button, pressed | `on-primary` #FFFFFF on `primary-active` #3730A3 | text 4.5 | 9.93:1 |
| danger button | `on-primary` #FFFFFF on `error` #B91C1C | text 4.5 | 6.47:1 |
| danger button, hover and pressed | `on-primary` #FFFFFF on `error-hover` #991B1B | text 4.5 | 8.31:1 |
| success text | `success` #15803D on `surface` #FFFFFF | text 4.5 | 5.02:1 |
| success notice | `success` #15803D on `success-soft` #F0FDF4 | text 4.5 | 4.79:1 |
| warning text | `warning` #B45309 on `surface` #FFFFFF | text 4.5 | 5.02:1 |
| warning notice | `warning` #B45309 on `warning-soft` #FFFBEB | text 4.5 | 4.84:1 |
| error text | `error` #B91C1C on `surface` #FFFFFF | text 4.5 | 6.47:1 |
| form error | `error` #B91C1C on `error-soft` #FEF2F2 | text 4.5 | 5.91:1 |
| info text (pending approval) | `info` #0369A1 on `surface` #FFFFFF | text 4.5 | 5.93:1 |
| info notice (pending approval) | `info` #0369A1 on `info-soft` #F0F9FF | text 4.5 | 5.57:1 |
| focus ring on white | `primary` #4F46E5 on `surface` #FFFFFF | UI 3 | 6.29:1 |
| focus ring on the soft surface | `primary` #4F46E5 on `surface-soft` #F5F5FF | UI 3 | 5.80:1 |
| input and secondary-button outline on white | `border-input` #64748B on `surface` #FFFFFF | UI 3 | 4.76:1 |
| control outline on the soft surface | `border-input` #64748B on `surface-soft` #F5F5FF | UI 3 | 4.39:1 |
| empty-state icon on the soft surface | `ink-muted` #64748B on `surface-soft` #F5F5FF | UI 3 | 4.39:1 |
| info icon and border | `info` #0369A1 on `info-soft` #F0F9FF | UI 3 | 5.57:1 |
| success icon and border | `success` #15803D on `success-soft` #F0FDF4 | UI 3 | 4.79:1 |
| warning icon and border | `warning` #B45309 on `warning-soft` #FFFBEB | UI 3 | 4.84:1 |
| error icon and border | `error` #B91C1C on `error-soft` #FEF2F2 | UI 3 | 5.91:1 |

## Rules

- Never rely on colour alone. Every status carries text or an icon: form errors and the notice banner have an icon and
  text, toasts keep Sonner's icons, the selected navigation entry has a start-edge bar and a heavier weight as well as
  the colour.
- Lavender is decorative only. Muted text is on white only. Border is for dividers only.
- Every interactive element has a visible focus ring: 2 px `primary`, 2 px offset, set once in the base layer
  (6.29:1 on white, 5.80:1 on the soft surface). Buttons and inputs have distinct hover, pressed and disabled states.
- Motion respects `prefers-reduced-motion`: transitions are removed and the busy spinner is slowed, not stopped.
- Shape: 4/8 px rhythm. Radius 8 px for inputs and buttons (`rounded-control`), 12 px for cards and dialogs
  (`rounded-card`). Borders are subtle and elevation is limited (`shadow-card`, `shadow-overlay`).
- RTL readiness: new and changed CSS uses logical properties (`ms`/`me`/`ps`/`pe`, `text-start`/`text-end`,
  `border-s`/`border-e`, `end-4`) instead of left/right. The Sonner toast position (top right) and the dialog centring
  transform have no logical equivalent and are unchanged. No Arabic translations and no RTL mode exist yet.

## Typography

| Role | Size / line height | Utility |
| --- | --- | --- |
| Caption | 12 / 18 | `text-caption` |
| UI label | 14 / 20 | `text-label` |
| Body | 16 / 26 | `text-body` |
| H3 | 24 / 32 | `text-h3` |
| H2 | 36 / 44 | `text-h2` |
| H1 | 48 / 56 | `text-h1` |

Use H2 and H1 sparingly in an operational UI. Weights used: 400, 500, 600.

- UI and body: Inter. Arabic text: IBM Plex Sans Arabic. Fallbacks: `system-ui`, `sans-serif`, and Noto Sans Arabic
  (named in the stack so it is used when installed; it is not bundled).
- Wordmark: Plus Jakarta Sans ExtraBold 800, only in the brand mark.
- All fonts are **self-hosted** through npm (`@fontsource/inter`, `@fontsource/ibm-plex-sans-arabic`,
  `@fontsource/plus-jakarta-sans`), only the Latin or Arabic subset and the weights above, imported in
  `frontend/src/fonts.ts`. No Google Fonts and no third-party CDN at runtime; the planned CSP allows same-origin assets
  only. Vite never inlines assets (`assetsInlineLimit: 0`), so fonts and the logo are separate same-origin files and no
  `data:` URI is needed. `frontend/src/styles/noCdn.test.ts` fails the build on any absolute URL, remote `@import`, or
  known font or CDN host in the frontend source or `index.html`.

## Logo and brand mark

- The approved K + stairs symbol is `frontend/src/assets/brand/khatwa-k.svg`, exported from Figma. It was checked
  before use: no script, no event-handler attributes, no external reference, no embedded image, no text or font
  dependency (its only `url()` references are its own two gradients). Geometry and colours are untouched. The only
  change is a lossless pass (svgo, removing the XML whitespace and attribute clutter; paths and colours verified
  identical): 1541 bytes before, 1525 after.
- `BrandMark` renders the symbol and the label from `PRODUCT_LABEL`. The text is the accessible name, so the symbol is
  decorative (`alt=""`, `aria-hidden`). Clear space around the whole mark is 25% of the symbol height, derived from the
  same variable that sizes the symbol. It appears on the login screens (all sign-in pages share `AuthCard`) and in
  the app header.
- The symbol is **not** used as a favicon and there are no dark-mode variants.

## Open items

1. **K fill mismatch.** The K symbol fill in the Figma logo is #4F36DB; the guide primary is #4F46E5. To be unified
   (the SVG was deliberately not recoloured).
2. **Logo and icon assets not delivered yet:** final logo SVGs (full lockup, horizontal and stacked, single-colour,
   reversed), the micro-mark for 16 and 32 px, the favicon, and the app icons (touch icon, PWA sizes).
3. **Name check pending:** trademark, social handles and domain for "Khatwa" and "Khatwa Control".
4. **Info colour pending approval:** #0369A1 replaces the guide's proposed #1D4ED8 (too close to the primary).
5. **Muted-on-soft pending approval:** using #475569 instead of #64748B on the soft surface is an implementation
   choice, made because the guide's pair is 4.39:1.
6. **Input outline** #64748B (`border-input`) and the derived tints (`*-soft`, hover and pressed shades) are
   implementation choices, not in guide v0.1.
