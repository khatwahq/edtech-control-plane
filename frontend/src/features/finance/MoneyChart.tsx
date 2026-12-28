import { useT } from "@/i18n";
import { formatMonthIn, formatMonthNameIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { niceMax } from "./expenses/helpers";
import { exponent, formatAxis } from "./format";
import { useFinanceText } from "./text";

const COLOURS = ["bg-chart-1", "bg-chart-2", "bg-chart-3", "bg-chart-4", "bg-chart-5"];

export interface MoneySeries {
  label: string;
  /** Whole minor units of the chart's one currency per month; null: nothing that month. */
  values: (number | null)[];
}

/** The parts of a month's bar: what is above zero is stacked upwards, a month of credit notes goes down from zero. */
function partsOf(series: MoneySeries[], month: number) {
  let up = 0;
  let down = 0;
  return series.flatMap(({ values }, index) => {
    const value = values[month];
    if (!value) return [];
    const from = value > 0 ? up : down + value;
    if (value > 0) up += value; else down += value;
    return [{ index, from, size: Math.abs(value), negative: value < 0 }];
  });
}

/**
 * Money over the months, in ONE currency, drawn as the Finance boards draw a chart (no chart library: lines and bars):
 * a bar per month, stacked by series (a provider). Every month's amounts are in its text, for a screen reader and on hover.
 */
export default function MoneyChart({ title, currency, months, series }: { title: string; currency: string; months: string[]; series: MoneySeries[] }) {
  const { language } = useT();
  const { tx, money } = useFinanceText();
  const one = 10 ** exponent(currency);
  const bars = months.map((_, index) => partsOf(series, index));
  const top = Math.max(0, ...bars.flat().map((part) => part.from + part.size));
  const low = Math.min(0, ...bars.flat().map((part) => part.from));
  const max = top > 0 ? niceMax(top / one) * one : 0;
  const min = low < 0 ? -niceMax(-low / one) * one : 0;
  const range = max - min || 1;
  const at = (value: number) => ((value - min) / range) * 100;
  const lines = [...new Set([min, 0, max / 2, max])];
  // zero is always written; an amount whose line is too near another's to be read under it is not
  const named = lines.filter((value) => value === 0 || (Math.abs(at(value) - at(0)) >= 8 && (value === max || value === min || at(max) - at(value) >= 8)));
  const stacked = series.length > 1;
  const gap = months.length > 36 ? "gap-px" : "gap-[3px]";
  const every = Math.ceil(months.length / 12); // a long period names some of its months, not one over the other
  const describe = (index: number) => `${formatMonthIn(months[index]!, language)}: ${series.map(({ label, values }) =>
    `${stacked ? `${label} ` : ""}${values[index] === null || values[index] === undefined ? tx("nothing") : money(values[index], currency)}`).join("; ")}`;
  return (
    <figure aria-label={title} className="m-0 flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <h3 className="m-0 text-[14px] font-semibold text-t1 ar:text-[14.5px]">{title}</h3>
      <div className="@container flex gap-2.5">
        <div aria-hidden="true" className="relative h-[170px] w-[58px] flex-none">
          {named.map((value) => (
            <span key={value} style={{ bottom: `${at(value)}%` }} className="absolute inset-x-0 flex h-0 items-center justify-end font-mono text-[11px] text-t3"><bdi dir="ltr">{formatAxis(value, currency).replace(/^[A-Z]{3} /, "")}</bdi></span>
          ))}
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-2">
          <div className="relative h-[170px]">
            {lines.map((value) => <span key={value} aria-hidden="true" style={{ bottom: `${at(value)}%` }} className={cn("absolute inset-x-0 h-px", value === 0 ? "bg-line-panel" : "bg-line")} />)}
            <ul className={cn("absolute inset-0 m-0 flex list-none p-0", gap)}>
              {months.map((month, index) => (
                <li key={month} title={describe(index)} className="relative h-full min-w-0 flex-1">
                  <span className="sr-only">{describe(index)}</span>
                  {bars[index]!.map((part) => (
                    <span key={part.index} aria-hidden="true" style={{ bottom: `${at(part.from)}%`, height: `max(${(part.size / range) * 100}%, 2px)` }}
                      className={cn("absolute inset-x-0", part.negative ? "bg-bad" : COLOURS[part.index % COLOURS.length], !stacked && "rounded-t-[3px]")} />
                  ))}
                </li>
              ))}
            </ul>
          </div>
          <div aria-hidden="true" className={cn("flex h-4", gap)}>
            {months.map((month, index) => (
              <span key={month} className="flex min-w-0 flex-1 justify-center whitespace-nowrap text-[11px] text-t3">
                {months.length > 12 ? index % every === 0 && <bdi dir="ltr" className={cn("flex-none", index % (every * 3) && "hidden @min-[480px]:inline")}>{`${month.slice(5, 7)}/${month.slice(2, 4)}`}</bdi> : <>
                  {/* Arabic's joined letters need more room than "Jan": on a narrow chart its months are numbers */}
                  <span className={language === "ar" ? "hidden @min-[620px]:inline" : undefined}>{language === "ar" ? formatMonthNameIn(month, language) : formatMonthNameIn(month, language).slice(0, 3)}</span>
                  {language === "ar" && <span className="@min-[620px]:hidden">{Number(month.slice(5, 7))}</span>}
                </>}
              </span>
            ))}
          </div>
        </div>
      </div>
      {stacked && (
        <ul aria-hidden="true" className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1.5 p-0 text-[12px] text-t3">
          {series.map(({ label }, index) => <li key={label} className="flex items-center gap-1.5"><span className={cn("size-2 rounded-[2px]", COLOURS[index % COLOURS.length])} /><span dir="auto">{label}</span></li>)}
        </ul>
      )}
    </figure>
  );
}
