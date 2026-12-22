import type { BrandField } from "./onboardingApi";

/** One field of the Brand form: its label, a one-line hint and how it is typed. The words are the person's, not the schema's. */
export interface FieldSpec {
  name: BrandField;
  label: string;
  hint?: string;
  placeholder?: string;
  /** Typed left to right even in an Arabic page (numbers, links, addresses of the web). */
  ltr?: boolean;
  optional?: boolean;
  maxLength?: number;
}

export interface FieldGroup {
  id: string;
  title: string;
  intro: string;
  fields: FieldSpec[];
}

/** A few well-known Google fonts the field suggests. Any other font from Google Fonts may be typed. */
export const FONT_SUGGESTIONS = ["Cairo", "Tajawal", "Almarai", "IBM Plex Sans Arabic", "Noto Sans Arabic", "Inter", "Poppins", "Roboto"];

export const COLOUR_FIELDS: FieldSpec[] = [
  { name: "color_primary", label: "Main colour", hint: "The colour of the header and buttons. White text sits on it, so it must be dark enough." },
  { name: "color_secondary", label: "Second colour", hint: "Used for highlights next to the main colour." },
  { name: "color_accent", label: "Accent colour", hint: "A bright colour for the second part of the name and small details." },
];

export const FONT_FIELDS: FieldSpec[] = [
  { name: "font_body", label: "Text font", hint: "The font of paragraphs and forms. Choose one that supports Arabic.", placeholder: "Cairo", ltr: true, maxLength: 60 },
  { name: "font_display", label: "Headline font", hint: "The font of titles. It can be the same one.", placeholder: "Cairo", ltr: true, maxLength: 60 },
];

export const NAME_GROUP: FieldGroup = {
  id: "name",
  title: "Name",
  intro: "How the brand is written in the header and on legal pages.",
  fields: [
    { name: "name_primary", label: "Brand name", hint: "The main part of the name, up to 40 characters.", maxLength: 40 },
    { name: "name_accent", label: "Second part of the name", hint: "Shown in the accent colour, for a two-tone name. Leave empty for a single colour.", optional: true, maxLength: 40 },
    { name: "legal_name", label: "Company name", hint: "The name used on contracts and in the footer.", maxLength: 120 },
    { name: "legal_name_en", label: "Company name in English", optional: true, maxLength: 120 },
  ],
};

export const MORE_GROUPS: FieldGroup[] = [
  {
    id: "contact",
    title: "Contact and support",
    intro: "Shown to the client's students and staff.",
    fields: [
      { name: "phone", label: "Phone", placeholder: "+20 100 000 0000", ltr: true, maxLength: 20 },
      { name: "whatsapp", label: "WhatsApp", hint: "The number students message for help.", placeholder: "+20 100 000 0000", ltr: true, optional: true, maxLength: 20 },
      { name: "email", label: "Email", placeholder: "hello@example.com", ltr: true, maxLength: 120 },
      { name: "address", label: "Address", maxLength: 200 },
      { name: "address_en", label: "Address in English", optional: true, maxLength: 200 },
      { name: "support_url", label: "Support link", hint: "A web page for help. Starts with https://", placeholder: "Paste the full page address", ltr: true, optional: true },
      { name: "facebook", label: "Facebook link", placeholder: "Paste the full page address", ltr: true, optional: true },
      { name: "instagram", label: "Instagram link", placeholder: "Paste the full page address", ltr: true, optional: true },
      { name: "youtube", label: "YouTube link", placeholder: "Paste the full page address", ltr: true, optional: true },
      { name: "tiktok", label: "TikTok link", placeholder: "Paste the full page address", ltr: true, optional: true },
    ],
  },
  {
    id: "page",
    title: "Page and legal details",
    intro: "Titles of the client's pages, money and the date of the legal texts.",
    fields: [
      { name: "meta_title", label: "Page title", hint: "Shown in the browser tab.", maxLength: 90 },
      { name: "meta_description", label: "Page description", hint: "One or two sentences that describe the platform.", maxLength: 300 },
      { name: "admin_title", label: "Staff area title", hint: "Shown in the browser tab of the staff area.", maxLength: 90 },
      { name: "currency_code", label: "Currency code", hint: "Three capital letters.", placeholder: "EGP", ltr: true, maxLength: 3 },
      { name: "currency_symbol", label: "Currency symbol", hint: "How the currency is written in Arabic.", maxLength: 12 },
      { name: "jurisdiction", label: "Governing law", hint: "The country whose laws govern the terms, as it reads after \"the laws of\".", maxLength: 120 },
      { name: "jurisdiction_en", label: "Governing law in English", optional: true, maxLength: 120 },
      { name: "effective_date", label: "Legal texts date", hint: "The month the current texts took effect, as year and month.", placeholder: "2026-12", ltr: true, maxLength: 7 },
      { name: "team_name", label: "Team name", hint: "\"The team will review your order\": the name of the team that does.", maxLength: 60 },
      { name: "rights_year", label: "Copyright year", placeholder: "2026", ltr: true, maxLength: 4 },
    ],
  },
];

export const LANGUAGES = [
  { value: "ar", label: "Arabic (right to left)" },
  { value: "en", label: "English (left to right)" },
];

export const ASSET_SPECS = [
  { role: "logo", label: "Logo", hint: "The brand's logo on a dark or coloured background. PNG, JPG, WebP or SVG.", required: true },
  { role: "iconmark", label: "Small mark", hint: "A square icon. If you skip it, the logo is used.", required: false },
  { role: "favicon", label: "Favicon", hint: "The little icon in the browser tab. ICO, PNG or SVG.", required: true },
] as const;

/** What the server accepts as a colour (#rgb or #rrggbb). */
export const HEX = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/;

/** Every field of the form, in the order the server lists them (backend brand_form.FIELDS). */
export const FIELD_NAMES: BrandField[] = [
  "name_primary", "name_accent", "legal_name", "legal_name_en", "color_primary", "color_secondary", "color_accent",
  "font_body", "font_display", "phone", "whatsapp", "email", "address", "address_en", "support_url", "facebook",
  "instagram", "youtube", "tiktok", "meta_title", "meta_description", "admin_title", "lang", "currency_code",
  "currency_symbol", "jurisdiction", "jurisdiction_en", "effective_date", "team_name", "rights_year",
];

/** Every field and picture of the form, in the order the page shows them: "the first that needs a look" follows it. */
export const DISPLAY_ORDER: string[] = [
  ...NAME_GROUP.fields.map((spec) => spec.name),
  ...COLOUR_FIELDS.map((spec) => spec.name),
  ...FONT_FIELDS.map((spec) => spec.name),
  ...ASSET_SPECS.map((spec) => spec.role),
  ...MORE_GROUPS.flatMap((group) => [...(group.id === "page" ? ["lang"] : []), ...group.fields.map((spec) => spec.name)]),
];

/**
 * Moves focus to the first field that needs a look, and scrolls it into view (Supervisor 19:37): its input, or the
 * button of a picture. Returns false when none of them is on the page.
 */
export function focusFirstProblem(container: HTMLElement | null, problems: Record<string, unknown>): boolean {
  if (!container) return false;
  for (const name of DISPLAY_ORDER) {
    if (!(name in problems)) continue;
    const holder = container.querySelector<HTMLElement>(`[data-brand-field="${name}"]`);
    const target = holder?.querySelector<HTMLElement>("input:not([type=color]):not([type=file]), button, [tabindex]:not([tabindex='-1'])");
    if (!holder || !target) continue;
    holder.scrollIntoView?.({ block: "center", behavior: "smooth" });
    target.focus({ preventScroll: true });
    return true;
  }
  return false;
}
