import type { AssetRole, BrandField } from "./onboardingApi";

/** The `brand.json` object (edtech-brand/1) the platform's preview draws from. */
export type BrandJson = Record<string, unknown>;

const FONT_NAME = /^[A-Za-z0-9][A-Za-z0-9 -]*$/;
const MAX_VALUE = 400;

/** The file name an upload gets in the brand files (`logo.png`), as the server names it. */
export type AssetNames = Partial<Record<AssetRole, string>>;

function fontsHref(draft: Record<BrandField, string>): string | null {
  const families: string[] = [];
  for (const key of ["font_body", "font_display"] as const) {
    const family = draft[key];
    if (FONT_NAME.test(family) && !families.includes(family)) families.push(family);
  }
  if (families.length === 0) return null;
  const query = families.map((family) => `family=${family.replaceAll(" ", "+")}:wght@400;600;700`).join("&");
  return `https://fonts.googleapis.com/css2?${query}&display=swap`;
}

function optional(target: Record<string, unknown>, key: string, value: string): void {
  if (value) target[key] = value;
}

/**
 * The brand.json for the typed (unsaved) values: a port of the server's `brand_form.build`, so the preview follows
 * every keystroke without a request. A test pins it to the server's own output for the same draft
 * (`fixtures/brand-json-parity.json`, checked by `tests/onboarding/test_brand_json_parity.py`).
 * `names` is role -> file name of what has been uploaded.
 */
export function buildBrandJson(slug: string, values: Record<BrandField, string>, names: AssetNames): BrandJson {
  const d = Object.fromEntries(Object.entries(values).map(([key, value]) => [key, String(value ?? "").trim().slice(0, MAX_VALUE)])) as Record<BrandField, string>;
  const stack = (family: string) => (FONT_NAME.test(family) ? `"${family}", sans-serif` : family);
  const paths = Object.fromEntries(Object.entries(names).map(([role, name]) => [role, `/${name}`])) as Partial<Record<AssetRole, string>>;
  const fallback = paths.logo ?? "/logo.png";

  const contact: Record<string, unknown> = { phone: d.phone, email: d.email, address: d.address };
  optional(contact, "addressEn", d.address_en);
  optional(contact, "whatsapp", d.whatsapp);
  const social: Record<string, unknown> = {};
  for (const key of ["facebook", "instagram", "youtube", "tiktok"] as const) optional(social, key, d[key]);
  const fonts: Record<string, unknown> = { body: stack(d.font_body), display: stack(d.font_display) };
  const href = fontsHref(d);
  if (href) fonts.googleFontsHref = href;
  const legal: Record<string, unknown> = { jurisdiction: d.jurisdiction, effectiveDate: d.effective_date };
  optional(legal, "jurisdictionEn", d.jurisdiction_en);

  const brand: BrandJson = { schema: "edtech-brand/1", slug, name: { primary: d.name_primary, accent: d.name_accent }, legalName: d.legal_name };
  optional(brand, "legalNameEn", d.legal_name_en);
  brand.contact = contact;
  brand.social = social;
  optional(brand, "supportUrl", d.support_url);
  brand.meta = { title: d.meta_title, description: d.meta_description, adminTitle: d.admin_title, lang: d.lang, dir: d.lang === "ar" ? "rtl" : "ltr" };
  brand.assets = { logoDark: paths.logo ?? fallback, iconmark: paths.iconmark ?? paths.logo ?? fallback, favicon: paths.favicon ?? "/favicon.ico" };
  brand.colors = { primary: d.color_primary, secondary: d.color_secondary, accent: d.color_accent };
  brand.fonts = fonts;
  brand.currency = { code: d.currency_code, symbolAr: d.currency_symbol };
  brand.legal = legal;
  brand.copy = { teamName: d.team_name, rightsYear: /^\d+$/.test(d.rights_year) ? Number(d.rights_year) : d.rights_year };
  brand.apiOrigin = null;
  return brand;
}
