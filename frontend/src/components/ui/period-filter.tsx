import { useState } from "react";

import { cairoToday, formatLongDay } from "@/lib/datetime";
import { PERIOD_NAMES, validRange, type PeriodChoice, type PeriodName } from "@/lib/period";
import { cn } from "@/lib/utils";
import { useT } from "@/i18n";

import { Button } from "./button";
import { DatePicker } from "./date-picker";
import { Popover, PopoverAnchor, PopoverContent } from "./popover";
import { SegmentedControl } from "./segmented-control";
import { SelectField } from "./select-field";

/**
 * The period of a report or number page: 7 days, 30 days, this month, last month, this year, a custom range, lifetime.
 * It is the Finance boards' row of pills on every page. The page says which periods its endpoint answers (`only`) and,
 * when it has a window of its own, names it (`defaultLabel`: chosen by default, nothing sent).
 */
export function PeriodFilter({ value, onChange, only, defaultLabel, className, variant = "segmented" }: {
  value: PeriodChoice;
  onChange: (value: PeriodChoice) => void;
  /** The options this page's endpoint answers; omit for all of them. */
  only?: readonly PeriodName[];
  /** The page's own window ("Last 12 months"); shown first and chosen when nothing was picked. */
  defaultLabel?: string;
  className?: string;
  /** "select" is the compact list, for a header with no room for the row. */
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
          {wrong && <p role="alert" className="basis-full text-sm text-bad">{t("period.invalid")}</p>}
        </>
      )}
    </div>
  );
}

/**
 * The period row of the Finance boards (Expenses, Vendors, Profit and loss): the pills of the Controls board, size
 * small, and for "Custom" a popover under them with the two days and "Show this period" (nothing is asked until the
 * range is valid, as the select variant). Any `only` subset keeps the order of PERIOD_NAMES.
 */
function PeriodSegmentsOf({ value, onChange, only, defaultLabel, className }: {
  value: PeriodChoice; onChange: (value: PeriodChoice) => void; only?: readonly PeriodName[]; defaultLabel?: string; className?: string;
}) {
  const { t } = useT();
  const names = PERIOD_NAMES.filter((name) => !only || only.includes(name));
  const options = [
    ...(defaultLabel ? [{ value: "default", label: defaultLabel }] : []),
    ...names.map((name) => ({ value: name, label: t(`period.${name}` as const) })),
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
  const { t, language } = useT();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(custom);
  const day = (text: string) => formatLongDay(text, language);
  const ready = validRange(draft.from, draft.to, cairoToday());
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverAnchor asChild>
        {/* nine pills are wider than a phone: the row scrolls in its own box, never the page (the padding keeps the focus ring whole) */}
        <div className={cn("-m-1 inline-flex min-w-0 max-w-[calc(100%+8px)] overflow-x-auto p-1", className)}>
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
        <span className="text-[14px] font-semibold text-t1">{t("period.customTitle")}</span>
        <div className="grid grid-cols-2 gap-3">
          <label className="flex min-w-0 flex-col gap-1.5 text-[12.5px] font-medium text-t2">{t("period.from")}
            <DatePicker aria-label={t("period.from")} value={draft.from} display={day} placeholder={t("period.fromDay")}
              onChange={(from) => setDraft((d) => ({ ...d, from }))} className="h-8 rounded-md text-[13.5px]" />
          </label>
          <label className="flex min-w-0 flex-col gap-1.5 text-[12.5px] font-medium text-t2">{t("period.to")}
            <DatePicker aria-label={t("period.to")} value={draft.to} display={day} placeholder={t("period.toDay")}
              onChange={(to) => setDraft((d) => ({ ...d, to }))} className="h-8 rounded-md text-[13.5px]" />
          </label>
        </div>
        {Boolean(draft.from || draft.to) && !ready && <p role="alert" className="m-0 text-[12.5px] text-bad">{t("period.invalid")}</p>}
        <div className="flex items-center gap-2 border-t border-line pt-3">
          <Button variant="ghost" size="compact" onClick={() => setOpen(false)}>{t("common.cancel")}</Button>
          <Button size="compact" className="ms-auto" disabled={!ready}
            onClick={() => { onCustom(draft.from, draft.to); setOpen(false); }}>{t("period.show")}</Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
