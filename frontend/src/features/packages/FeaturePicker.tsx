import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { featureLabel, missingRequirements } from "./featureRules";
import type { CatalogFeature } from "./packagesApi";

/** The keys of a set as badges, in the order given (the server keeps catalog order). */
export function FeatureBadges({ catalog, features }: { catalog: CatalogFeature[] | undefined; features: string[] }) {
  const fill = useFilledBoardText();
  if (!features.length) return <span className="text-muted-foreground">{fill("None · state")}</span>;
  return (
    <ul className="flex flex-wrap gap-1.5" aria-label={fill("Features")}>
      {features.map((key) => (
        <li key={key}><Badge variant="secondary">{fill(featureLabel(catalog, key))}</Badge></li>
      ))}
    </ul>
  );
}

/**
 * The choosable catalog keys as checkboxes. A control switch (suspended mode follows the client's status, never a
 * package) and a key not released yet are listed apart, without a checkbox. The server checks every rule again.
 */
export function FeaturePicker({ catalog, value, onChange, legend }: {
  catalog: CatalogFeature[];
  value: string[];
  onChange: (next: string[]) => void;
  legend?: string;
}) {
  const fill = useFilledBoardText();
  const comma = useT().language === "ar" ? "، " : ", ";
  const names = (keys: string[]) => keys.map((key) => fill(featureLabel(catalog, key))).join(comma);
  const choosable = catalog.filter((feature) => feature.choosable);
  const offered = catalog.filter((feature) => !feature.choosable);
  const toggle = (key: string, on: boolean) =>
    onChange(catalog.map((feature) => feature.key).filter((candidate) => (candidate === key ? on : value.includes(candidate))));
  const missing = missingRequirements(catalog, value);
  return (
    <fieldset className="grid gap-3">
      <legend className="mb-2 text-sm font-medium">{legend ?? fill("Features")}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {choosable.map((feature) => {
          const id = `feature-${feature.key}`;
          return (
            <div key={feature.key} className="flex items-start gap-3 rounded-md border p-3">
              <Checkbox id={id} checked={value.includes(feature.key)} onCheckedChange={(on) => toggle(feature.key, on === true)}
                aria-describedby={`${id}-hint`} className="mt-0.5" />
              <div className="min-w-0">
                <label htmlFor={id} className="text-sm font-medium text-foreground">{fill(feature.label)}</label>
                <p id={`${id}-hint`} className="text-xs text-muted-foreground">
                  {fill(feature.description)}
                  {feature.requires.length ? ` ${fill("Needs: {names}.", { names: names(feature.requires) })}` : ""}
                </p>
              </div>
            </div>
          );
        })}
      </div>
      {missing.length > 0 && (
        <p role="alert" className="text-sm text-red-600">
          {fill("Some modules need others that are off:")} {names(missing)}.
        </p>
      )}
      {offered.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {fill("Not offered here:")}{" "}
          {offered.map((feature) => `${fill(feature.label)} (${fill(feature.control ? "follows the client's status" : "not released yet")})`).join(comma)}.
        </p>
      )}
    </fieldset>
  );
}
