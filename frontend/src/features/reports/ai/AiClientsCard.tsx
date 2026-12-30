import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { Soon } from "@/features/finance/expenses/bits";
import { amountDigits } from "@/features/khatwa-ai/format";
import { useAiText } from "@/features/khatwa-ai/text";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ClientName, Dash, NotMeasuredBox } from "../kit/Figures";
import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { AiMoneyFigures, AiReport } from "../reportsApi";
import { countText, percentOf } from "../words";
import { INCOMPLETE, whyText } from "./words";

const MAKERS = [["anthropic_micro", "Claude"], ["deepseek_micro", "DeepSeek"], ["openai_micro", "OpenAI"]] as const;

/** Each client's use beside what it cost us, by provider, and what it left. Dollars, as the service gives them. */
export function AiClientsCard({ report }: { report: AiReport }) {
  const fill = useFilledBoardText();
  const { tx } = useAiText();
  const title = fill("Per client and provider");
  const { money, by_client: rows } = report;
  const number = (value: number | null) => (value === null ? <NotMeasuredBox /> : <span className="font-mono text-[12.5px]">{countText(value)}</span>);
  // a client that is not counted has its money here and none of its numbers; asked for alone, it has them
  const use = (row: AiReport["by_client"][number], value: number | null) => (row.counted === false && !report.client && value === null
    ? <span className="text-[12.5px]"><Dash why={fill("Not counted in this period: a trial, our own, archived, or not live yet. Only its money is here.")} /></span> : number(value));
  const dollars = (micro: number | null | undefined, className?: string) => (micro === null || micro === undefined ? <NotMeasuredBox />
    : <bdi dir="ltr" className={cn("font-mono text-[12.5px]", micro < 0 && "text-bad", className)}>{micro < 0 ? "−" : ""}${amountDigits(Math.abs(micro), Math.abs(micro) < 1_000_000 && micro !== 0 ? 2 : 0)}</bdi>);
  const makers = MAKERS.filter(([key]) => [money.totals, ...rows.map((row) => row.money)].some((one) => (one?.llm[key] ?? 0) > 0));
  const paid = money.why === null;
  const figures = (one: AiMoneyFigures | null) => !paid ? [] : [
    dollars(one?.azure_micro), ...makers.map(([key]) => dollars(one?.llm[key])), dollars(one?.server_micro), dollars(one?.revenue_micro), dollars(one?.profit_micro, "font-semibold"),
    one?.margin_bp === null || one?.margin_bp === undefined ? <NotMeasuredBox key="margin" /> : <bdi key="margin" dir="ltr" className={cn("font-mono text-[12.5px]", one.margin_bp < 0 && "text-bad")}>{percentOf(one.margin_bp)}</bdi>,
  ];
  const heads = [fill("Client · section"), fill("Minutes"), fill("Attempts · report"), fill("Students"), fill("Score"),
    ...(paid ? ["Azure", ...makers.map(([, name]) => name), fill("Server · report"), fill("Revenue · section"), fill("Profit"), fill("Margin · section")] : [])];
  const notes = paid ? money.incomplete.map((code) => (INCOMPLETE[code] ? tx(INCOMPLETE[code]) : "")).filter(Boolean) : [`${whyText(money.why, fill)} ${fill("So the money is not shown.")}`];
  return (
    <ReportCard title={title} sub={paid ? fill("In dollars, without an exchange rate. The server's cost is shared by minutes.") : undefined} foot={notes.length > 0 ? notes.join(" ") : undefined}
      action={<Soon><Button variant="ghost" size="compact" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />Excel</Button></Soon>}
      table={rows.length === 0 ? <CardNote>{fill("Nobody used it in this period.")}</CardNote> : (
        <ReportTable label={title} gap={8} min={paid ? 900 : 480} cols={`minmax(0,1.5fr) repeat(${heads.length - 1}, minmax(0,1fr))`} columns={heads.map((head, index) => ({ key: String(index), head }))}
          rows={[
            ...rows.map((row) => ({ key: row.client.id, cells: [<ClientName key="name" name={row.client.name} />, use(row, row.minutes), use(row, row.attempts), use(row, row.students), use(row, row.score), ...figures(row.money)] })),
            ...(report.client ? [] : [{ key: "total", strong: true, tone: "soft" as const, cells: [fill("Total"), number(report.minutes.count), number(report.attempts.count), number(report.students.count), number(report.score.average), ...figures(money.totals)] }]),
          ]} />
      )} />
  );
}
