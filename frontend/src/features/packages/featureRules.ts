import type { CatalogFeature } from "./packagesApi";

/** A catalog key's label, or the key itself when the catalog does not name it (a key from an older catalog). */
export function featureLabel(catalog: CatalogFeature[] | undefined, key: string): string {
  return catalog?.find((feature) => feature.key === key)?.label ?? key;
}

/** The keys this set enables that need another key the set leaves out: shown before the server refuses them. */
export function missingRequirements(catalog: CatalogFeature[], chosen: string[]): string[] {
  const have = new Set(chosen);
  return [...new Set(catalog.filter((feature) => have.has(feature.key)).flatMap((feature) => feature.requires))]
    .filter((key) => !have.has(key));
}
