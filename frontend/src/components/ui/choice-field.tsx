import { SearchableSelect, type ChoiceOption } from "./searchable-select";
import { SegmentedControl } from "./segmented-control";
import { Switch } from "./switch";
import { choiceControl } from "@/lib/choiceControl";

/**
 * One choice from a known set, drawn as the control its size calls for: 2 to 4 options segmented, 5 to 20 a select, more than
 * 20 a select with search. (A plain on/off is a Switch, used on its own: a pair of named options is still segmented, which
 * is why 2 is segmented here and the "switch" answer applies only to booleans, see `kind`.)
 */
export function ChoiceField({ kind = "pick", value, onValueChange, options, label, placeholder, searchLabel, noMatches, defaultLabel, footer, id, invalid, disabled, disabledHint, "aria-describedby": describedBy }: {
  kind?: "pick" | "boolean";
  value: string;
  onValueChange: (value: string) => void;
  options: ChoiceOption[];
  label: string;
  placeholder: string;
  searchLabel?: string;
  noMatches?: string;
  defaultLabel?: string;
  footer?: React.ReactNode;
  id?: string;
  invalid?: boolean;
  disabled?: boolean;
  disabledHint?: string;
  "aria-describedby"?: string;
}) {
  const control = kind === "boolean" ? "switch" : choiceControl(options.length) === "switch" ? "segmented" : choiceControl(options.length);
  if (control === "switch") {
    return <Switch id={id} aria-label={label} checked={value === "on"} disabled={disabled} onCheckedChange={(on) => onValueChange(on ? "on" : "off")} />;
  }
  if (control === "segmented") {
    return <SegmentedControl label={label} value={value} onValueChange={onValueChange} options={options.map((o) => ({ value: o.value, label: o.label, locked: o.locked, lockedReason: o.lockedReason }))} />;
  }
  return (
    <SearchableSelect id={id} label={label} value={value} onValueChange={onValueChange} options={options} placeholder={placeholder}
      search={control === "search" || options.length >= 8} searchLabel={searchLabel} noMatches={noMatches} defaultLabel={defaultLabel}
      footer={footer} invalid={invalid} disabled={disabled} disabledHint={disabledHint} aria-describedby={describedBy} />
  );
}
