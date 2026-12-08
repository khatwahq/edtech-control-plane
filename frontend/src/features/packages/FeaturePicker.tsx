import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";

import { featureLabel, missingRequirements } from "./featureRules";
import type { CatalogFeature } from "./packagesApi";

/** The keys of a set as badges, in the order given (the server keeps catalog order). */
export function FeatureBadges({ catalog, features }: { catalog: CatalogFeature[] | undefined; features: string[] }) {
  if (!features.length) return <span className="text-muted-foreground">None</span>;
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label="Features">
      {features.map((key) => (
        <li key={key}><Badge variant="secondary">{featureLabel(catalog, key)}</Badge></li>
      ))}
    </ul>
  );
}

/**
 * The choosable catalog keys as checkboxes. A control switch (suspended mode follows the client's status, never a
 * package) and a key not released yet are listed apart, without a checkbox. The server checks every rule again.
 */
export function FeaturePicker({ catalog, value, onChange, legend = "Features" }: {
  catalog: CatalogFeature[];
  value: string[];
  onChange: (next: string[]) => void;
  legend?: string;
}) {
  const choosable = catalog.filter((feature) => feature.choosable);
  const offered = catalog.filter((feature) => !feature.choosable);
  const toggle = (key: string, on: boolean) =>
    onChange(catalog.map((feature) => feature.key).filter((candidate) => (candidate === key ? on : value.includes(candidate))));
  const missing = missingRequirements(catalog, value);
  return (
    <fieldset className="grid gap-3">
      <legend className="mb-2 text-sm font-medium">{legend}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {choosable.map((feature) => {
          const id = `feature-${feature.key}`;
          return (
            <div key={feature.key} className="flex items-start gap-3 rounded-md border p-3">
              <Checkbox id={id} checked={value.includes(feature.key)} onCheckedChange={(on) => toggle(feature.key, on === true)}
                aria-describedby={`${id}-hint`} className="mt-0.5" />
              <div className="min-w-0">
                <label htmlFor={id} className="text-sm font-medium text-foreground">{feature.label}</label>
                <p id={`${id}-hint`} className="text-xs text-muted-foreground">
                  {feature.description}
                  {feature.requires.length ? ` Needs: ${feature.requires.map((key) => featureLabel(catalog, key)).join(", ")}.` : ""}
                </p>
              </div>
            </div>
          );
        })}
      </div>
      {missing.length > 0 && (
        <p role="alert" className="text-sm text-red-600">
          Also needed by the features chosen: {missing.map((key) => featureLabel(catalog, key)).join(", ")}.
        </p>
      )}
      {offered.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Not offered here:{" "}
          {offered.map((feature) => `${feature.label} (${feature.control ? "follows the client's status" : "not released yet"})`).join("; ")}.
        </p>
      )}
    </fieldset>
  );
}
