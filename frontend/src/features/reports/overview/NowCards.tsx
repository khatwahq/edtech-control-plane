import { Check, Info, TriangleAlert } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { formatDayRange } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { CardNote, ReportCard } from "../kit/ReportCard";
import type { OverviewReport } from "../reportsApi";
import { unbroken } from "../kit/unbroken";
import { attentionText, weekLines } from "./sentences";

const UNSEEN = { money: "late invoices", client_health: "client health", backups: "backups" } as const;

/** What needs a person today, the most urgent first, each with the page where it is dealt with. */
export function AttentionCard({ report, query }: { report: OverviewReport; query: string }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { items, hidden, as_of } = report.attention;
  const now = new Date();
  const told = items.map((item) => attentionText(item, as_of, query, now, language, fill));
  const unseen = hidden.map((name) => fill(UNSEEN[name])).join(language === "ar" ? "، " : ", ");
  return (
    <ReportCard title={fill("Needs you · report")} foot={unseen ? fill("Not looked at, because you have no permission to see it: {what}.", { what: unseen }) : undefined}
      chart={told.length === 0 ? <CardNote>{fill(hidden.length === Object.keys(UNSEEN).length ? "Nothing was looked at." : "Nothing needs you today.")}</CardNote> : (
        <ul className="m-0 flex list-none flex-col p-0">
          {told.map((row) => (
            <li key={row.key} className="flex min-h-[60px] items-center gap-2.5 border-t border-line py-2">
              <span aria-hidden="true" className={cn("size-2 flex-none rounded-full", row.tone === "bad" ? "bg-bad-fill" : "bg-warning")} />
              <div className="flex min-w-0 flex-1 flex-col gap-px">
                <span className="text-[13.5px] font-semibold leading-[1.55] text-t1">{unbroken(row.title)}</span>
                <span className="text-[12.5px] leading-[1.55] text-t3">{unbroken(row.detail)}</span>
              </div>
              <Button asChild variant="secondary" size="compact" className="flex-none"><Link to={row.to} aria-label={`${fill("Open · report")}: ${row.title}`}>{fill("Open · report")}</Link></Button>
            </li>
          ))}
        </ul>
      )} />
  );
}

const MARK = { good: [Check, "text-ok-text"], warn: [TriangleAlert, "text-warn-text"], info: [Info, "text-primary-text"] } as const;

/** With one client chosen the sales line is left out: leads are of no client. */
export function WeekCard({ week, oneClient }: { week: OverviewReport["week"]; oneClient: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const lines = weekLines(week, oneClient, language, fill).filter((line) => !oneClient || line.key !== "sales");
  return (
    <ReportCard title={fill("What changed this week")} sub={fill("{range}. Sentences written from the numbers.", { range: formatDayRange(week.from, week.to, language) })}
      chart={lines.length === 0 ? <CardNote>{fill("Nothing was measured in these 7 days.")}</CardNote> : (
        <ul className="m-0 flex list-none flex-col p-0">
          {lines.map((line) => {
            const [Mark, colour] = MARK[line.mark];
            return <li key={line.key} className="flex items-start gap-2.5 border-t border-line py-2.5 text-[13.5px] leading-[1.65] text-t2"><Mark aria-hidden="true" strokeWidth={1.75} className={cn("mt-1 size-3.5 flex-none", colour)} /><span>{line.text}</span></li>;
          })}
        </ul>
      )} />
  );
}
