import { StatusBadge } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { featureLabel, missingRequirements } from "./featureRules";
import type { CatalogFeature } from "./packagesApi";

/** The keys of a set as badges, in the order given (the server keeps catalog order). */
export function FeatureBadges({ catalog, features }: { catalog: CatalogFeature[] | undefined; features: string[] }) {
  const fill = useFilledBoardText();
  if (!features.length) return <span className="text-t3">{fill("None · state")}</span>;
  return (
    <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0" aria-label={fill("Modules")}>
      {features.map((key) => <li key={key}><StatusBadge>{fill(featureLabel(catalog, key))}</StatusBadge></li>)}
    </ul>
  );
}

/**
 * The choosable catalog keys, a switch each. A control switch (suspended mode follows the client's status, never a
 * package) and a key not released yet are listed apart, without a switch. The server checks every rule again.
 */
export function FeaturePicker({ catalog, value, onChange, legend }: {
  catalog: CatalogFeature[];
  value: string[];
  onChange: (next: string[]) => void;
  legend: string;
}) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const comma = language === "ar" ? "، " : ", ";
  const names = (keys: string[]) => keys.map((key) => fill(featureLabel(catalog, key))).join(comma);
  const choosable = catalog.filter((feature) => feature.choosable);
  const others = catalog.filter((feature) => !feature.choosable);
  const missing = missingRequirements(catalog, value);
  return (
    <fieldset className="m-0 grid min-w-0 gap-3 border-0 p-0">
      <legend className="mb-2 p-0 text-[13px] font-medium text-t1">{legend}</legend>
      <div className="rounded-lg border border-line px-3.5">
        {choosable.map((feature, index) => (
          <div key={feature.key} className={cn("flex items-center gap-3 py-2.5", index > 0 && "border-t border-line")}>
            <Switch checked={value.includes(feature.key)} aria-label={fill(feature.label)} aria-describedby={`feature-${feature.key}-hint`}
              onCheckedChange={(on) => onChange(catalog.map((one) => one.key).filter((key) => (key === feature.key ? on : value.includes(key))))} />
            <span id={`feature-${feature.key}-hint`} className="flex min-w-0 flex-col gap-0.5">
              <span className="text-[13.5px] font-medium text-t1">{fill(feature.label)}</span>
              <span className="text-[12px] leading-[1.6] text-t3">{fill(feature.description)}{feature.requires.length > 0 && <> {fill("Needs: {names}.", { names: names(feature.requires) })}</>}</span>
            </span>
          </div>
        ))}
      </div>
      {missing.length > 0 && <p role="alert" className="m-0 text-[12.5px] leading-[1.6] text-bad">{fill("Some modules need others that are off:")} {names(missing)}.</p>}
      {others.length > 0 && (
        <p className="m-0 text-[12px] leading-[1.6] text-t3">
          {fill("Not offered here:")} {others.map((feature) => `${fill(feature.label)} (${fill(feature.control ? "follows the client's status" : "not released yet")})`).join(comma)}.
        </p>
      )}
    </fieldset>
  );
}
