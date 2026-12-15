/**
 * A client's slug, checked as fleet's server checks it (backend fleet/validators.py `SLUG`, `RESERVED_SLUGS`,
 * `validate_client_slug`; at most 63 characters): lower-case letters and digits in groups joined by single hyphens, and
 * never a name reserved for a service account in the image registry. A test reads that file, so the two cannot drift.
 * The server checks it again, and a slug another client holds is its 409 `slug_taken`.
 */
export const CLIENT_SLUG = /^[a-z0-9]+(-[a-z0-9]+)*$/;
export const CLIENT_SLUG_MAX = 63;
export const RESERVED_CLIENT_SLUGS = ["mirror", "admin", "administrator", "anonymous", "root", "zot", "registry", "edtech"];

export const CLIENT_SLUG_HINT = "Lower-case letters, digits and single hyphens (for example sample-teacher). Set once: it cannot change later.";

/** The sentence for a slug the server would refuse, or null when it follows the rules (an empty one: null too). */
export function clientSlugError(slug: string): string | null {
  if (!slug) return null;
  if (slug.length > CLIENT_SLUG_MAX) return `At most ${CLIENT_SLUG_MAX} characters.`;
  if (!CLIENT_SLUG.test(slug)) return "Lower-case letters, digits and single hyphens only, with no hyphen at either end.";
  if (RESERVED_CLIENT_SLUGS.includes(slug)) return "This name is reserved for a service account. Choose another.";
  return null;
}

/** A slug suggested from a name: ASCII letters and digits in lower case, runs of anything else become one hyphen, cut to the limit. */
export function slugifyClientName(name: string): string {
  const slug = name
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, CLIENT_SLUG_MAX)
    .replace(/-+$/g, "");
  return slug;
}
