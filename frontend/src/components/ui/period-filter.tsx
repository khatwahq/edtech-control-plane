import { useState } from "react";

import { cairoToday, formatLongDay } from "@/lib/datetime";
import { PERIOD_NAMES, validRange, type PeriodChoice, type PeriodName } from "@/lib/period";
import { cn } from "@/lib/utils";
import { useT } from "@/i18n";

import { useBoardText } from "@/pages/designV2/useBoardText";

import { Button } from "./button";
import { DatePicker } from "./date-picker";
import { Popover, PopoverAnchor, PopoverContent } from "./popover";
import { SegmentedControl } from "./segmented-control";
import { SelectField } from "./select-field";

/**
 * The period of a report or number page (design: the DS select, with two day pickers for a custom range): 7 days,
 * 30 days, this month, last month, this year, a custom range, lifetime. The page says which of them its endpoint
 * answers (`only`) and, when it has a window of its own, names it (`defaultLabel`: chosen by default, nothing sent).
 * No board exists for this control: it reuses the select and the date picker as the other filters do.
 */
export function PeriodFilter({ value, onChange, only, defaultLabel, className, variant = "select" }: {
  value: PeriodChoice;
  onChange: (value: PeriodChoice) => void;
  /** The options this page's endpoint answers; omit for all of them. */
  only?: readonly PeriodName[];
  /** The page's own window ("Last 12 months"); shown first and chosen when nothing was picked. */
  defaultLabel?: string;
  className?: string;
  /** "segmented" is the Finance boards' row of pills with a "Custom period" popover; "select" the compact list. */
  variant?: "select" | "segmented";
}) {
  const { t, language, dir } = useT();
  if (variant === "segmented") return <PeriodSegmentsOf value={value} onChange={onChange} only={only} defaultLabel={defaultLabel} className={className} />;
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

const SEGMENT_TEXT: Record<PeriodName, string> = {
  "7d": "7 days", "30d": "30 days", this_month: "This month", last_month: "Last month", this_year: "This year", custom: "Custom", lifetime: "Lifetime",
};

/**
 * The period row of the Finance boards (Expenses, Vendors, Profit and loss): the pills of the Controls board, size
 * small, and for "Custom" a popover under them with the two days and "Show this period" (nothing is asked until the
 * range is valid, as the select variant). Any `only` subset keeps the order of PERIOD_NAMES.
 */
function PeriodSegmentsOf({ value, onChange, only, defaultLabel, className }: {
  value: PeriodChoice; onChange: (value: PeriodChoice) => void; only?: readonly PeriodName[]; defaultLabel?: string; className?: string;
}) {
  const tx = useBoardText();
  const names = PERIOD_NAMES.filter((name) => !only || only.includes(name));
  const options = [
    ...(defaultLabel ? [{ value: "default", label: defaultLabel }] : []),
    ...names.map((name) => ({ value: name, label: tx(SEGMENT_TEXT[name]) })),
  ];
  return <PeriodSegments value={value.name} options={options} custom={{ from: value.from, to: value.to }} className={className}
    onSelect={(name) => onChange({ ...value, name: name as PeriodChoice["name"] })} onCustom={(from, to) => onChange({ name: "custom", from, to })} />;
}

/**
 * The pills and the "Custom period" popover on their own: `options` are the page's choices (the value "custom" opens the
 * popover), `onSelect` hears every other one, `onCustom` the days of "Show this period".
 */
export function PeriodSegments({ value, options, custom, onSelect, onCustom, className }: {
  value: string; options: { value: string; label: string }[]; custom: { from: string; to: string };
  onSelect: (value: string) => void; onCustom: (from: string, to: string) => void; className?: string;
}) {
  const tx = useBoardText();
  const { t, language } = useT();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(custom);
  const day = (text: string) => formatLongDay(text, language);
  const ready = validRange(draft.from, draft.to, cairoToday());
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverAnchor asChild>
        <div className={cn("inline-flex", className)}>
          <SegmentedControl size="sm" className="[&>*]:h-[22px]" label={t("period.label")} value={value}
            options={options}
            onValueChange={(name) => {
              if (name === "custom") { setDraft(custom); setOpen(true); return; }
              setOpen(false);
              onSelect(name);
            }} />
        </div>
      </PopoverAnchor>
      <PopoverContent align="start" className="flex w-[330px] flex-col gap-3 rounded-xl border-line-panel bg-raised p-3.5 shadow-float">
        <span className="text-[14px] font-semibold text-t1">{tx("Custom period")}</span>
        <div className="grid grid-cols-2 gap-3">
          <label className="flex min-w-0 flex-col gap-1.5 text-[12.5px] font-medium text-t2">{tx("From")}
            <DatePicker aria-label={t("period.from")} value={draft.from} display={day} placeholder={t("period.fromDay")}
              onChange={(from) => setDraft((d) => ({ ...d, from }))} className="h-8 rounded-md text-[13.5px]" />
          </label>
          <label className="flex min-w-0 flex-col gap-1.5 text-[12.5px] font-medium text-t2">{tx("To")}
            <DatePicker aria-label={t("period.to")} value={draft.to} display={day} placeholder={t("period.toDay")}
              onChange={(to) => setDraft((d) => ({ ...d, to }))} className="h-8 rounded-md text-[13.5px]" />
          </label>
        </div>
        {Boolean(draft.from || draft.to) && !ready && <p role="alert" className="m-0 text-[12.5px] text-bad">{t("period.invalid")}</p>}
        <div className="flex items-center gap-2 border-t border-line pt-3">
          <Button variant="ghost" size="compact" onClick={() => setOpen(false)}>{tx("Cancel")}</Button>
          <Button size="compact" className="ms-auto" disabled={!ready}
            onClick={() => { onCustom(draft.from, draft.to); setOpen(false); }}>{tx("Show this period")}</Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
