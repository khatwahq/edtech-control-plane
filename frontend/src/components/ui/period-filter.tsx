import { cairoToday, formatLongDay } from "@/lib/datetime";
import { PERIOD_NAMES, validRange, type PeriodChoice, type PeriodName } from "@/lib/period";
import { cn } from "@/lib/utils";
import { useT } from "@/i18n";

import { DatePicker } from "./date-picker";
import { SelectField } from "./select-field";

/**
 * The period of a report or number page (design: the DS select, with two day pickers for a custom range): 7 days,
 * 30 days, this month, last month, this year, a custom range, lifetime. The page says which of them its endpoint
 * answers (`only`) and, when it has a window of its own, names it (`defaultLabel`: chosen by default, nothing sent).
 * No board exists for this control: it reuses the select and the date picker as the other filters do.
 */
export function PeriodFilter({ value, onChange, only, defaultLabel, className }: {
  value: PeriodChoice;
  onChange: (value: PeriodChoice) => void;
  /** The options this page's endpoint answers; omit for all of them. */
  only?: readonly PeriodName[];
  /** The page's own window ("Last 12 months"); shown first and chosen when nothing was picked. */
  defaultLabel?: string;
  className?: string;
}) {
  const { t, language, dir } = useT();
  const names = PERIOD_NAMES.filter((name) => !only || only.includes(name));
  const options = [
    ...(defaultLabel ? [{ value: "default", label: defaultLabel }] : []),
    ...names.map((name) => ({ value: name, label: t(`period.${name}` as const) })),
  ];
  const today = cairoToday();
  const wrong = value.name === "custom" && Boolean(value.from || value.to) && !validRange(value.from, value.to, today);
  const day = (day: string) => formatLongDay(day, language);
  return (
    <div className={cn("flex flex-wrap items-start gap-2", className)}>
      <SelectField
        aria-label={t("period.label")}
        value={value.name}
        onValueChange={(name) => onChange({ ...value, name: name as PeriodChoice["name"] })}
        options={options}
        dir={dir}
        className="h-10 w-52"
      />
      {value.name === "custom" && (
        <>
          <DatePicker aria-label={t("period.from")} value={value.from} display={day} placeholder={t("period.fromDay")}
            onChange={(from) => onChange({ ...value, from })} className="h-10 w-64" />
          <DatePicker aria-label={t("period.to")} value={value.to} display={day} placeholder={t("period.toDay")}
            onChange={(to) => onChange({ ...value, to })} className="h-10 w-64" />
          {wrong && <p role="alert" className="basis-full text-sm text-red-700">{t("period.invalid")}</p>}
        </>
      )}
    </div>
  );
}
