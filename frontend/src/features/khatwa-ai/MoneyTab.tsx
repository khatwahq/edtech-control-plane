import { useMe } from "@/features/auth/useMe";
import { hasPermission } from "@/features/auth/permissions";
import { StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import type { PeriodParams } from "@/lib/period";

import { minutes } from "./format";
import { AI_COSTS, type AiIncomplete, type AiMoneyRow, useGetAiMoneyQuery } from "./khatwaAiApi";
import { useAiText, useAmountText } from "./text";
import { Amount, Card, Cell, ClientName, Kpis, Meter, Mono, NotConnected, Note, Quiet, ReadState, Row, Table } from "./ui";

const COLS = "grid-cols-[minmax(0,1.3fr)_minmax(0,.8fr)_minmax(0,.7fr)_minmax(0,.8fr)_minmax(0,.7fr)_minmax(0,.9fr)_70px]";
const percent = (basisPoints: number | null) => (basisPoints === null ? "—" : `${Math.round(basisPoints / 100)}%`);

const INCOMPLETE: Record<AiIncomplete, string> = {
  costs_unavailable: "The AI service does not report costs yet, so cost, profit and margin are not known.",
  no_plan: "A client that used minutes has no subscription recorded, so total profit and margin are not known.",
  server_cost_unknown: "The server's monthly cost is not recorded for every day of this period, so cost, profit and margin are not known.",
  provider_split_unknown: "Some older attempts have a total cost only, not split between Azure and LLM.",
  unlinked_usage: "The totals include usage that is not linked to a client here.",
  undated_request: "An approved pack has no date, so its price may be missing.",
};

/** What the service brings in against what it costs, as the API adds it up: this page never sums or converts money itself. */
export function MoneyTab({ params }: { params: PeriodParams }) {
  const { tx } = useAiText();
  const { t, tc, recordings } = useCounts();
  const text = useAmountText();
  const allowed = hasPermission(useMe(), AI_COSTS);
  const report = useGetAiMoneyQuery(params, { skip: !allowed });

  if (!allowed) return <Note>{tx("Amounts need the AI costs permission.")}</Note>;
  const data = report.currentData;
  if (!data) return <ReadState error={report.isFetching ? undefined : report.error} retry={() => void report.refetch()} />;
  if (!data.enabled) return <NotConnected />;
  const { totals, currency, gpu } = data;
  const kpi = (micro: number | null) => <Amount plain micro={micro} currency={currency} className="font-semibold" unitClassName="text-[16.1px] font-medium" />;
  const { assessments } = totals;
  // the averages leave the teachers' recordings out, so the sentence that explains them does too
  const taught = data.teacher_recordings?.count ? data.teacher_recordings : null;
  const used = totals.used_ms === null ? null : totals.used_ms - (taught?.used_ms ?? 0);
  const cost = totals.cost_micro === null || taught?.cost_micro === null ? null : totals.cost_micro - (taught?.cost_micro ?? 0);
  // an AI service without its cost report also has no split and no server share: one sentence says it all
  const reasons = data.costs_available ? data.incomplete : (["costs_unavailable", ...data.incomplete.filter((reason) => reason === "no_plan" || reason === "unlinked_usage")] satisfies AiIncomplete[]);
  const wholeMonth = gpu.break_even_ms === gpu.break_even_month_ms;

  return (
    <>
      {reasons.length > 0 && <Note>{reasons.map((reason) => tx(INCOMPLETE[reason] ?? "Some amounts of this period are not complete.")).join(" ")}</Note>}
      <Kpis items={[
        { label: tx("Revenue"), value: kpi(totals.revenue_micro), sub: tc(data.clients.length) },
        { label: tx("Cost"), value: kpi(totals.cost_micro), sub: tx(totals.llm?.openai_micro ? "Azure + Claude + DeepSeek + OpenAI + server" : "Azure + Claude + DeepSeek + server") },
        { label: tx("Gross profit"), value: kpi(totals.profit_micro), sub: tx("after provider and server cost"), tone: totals.profit_micro !== null && totals.profit_micro >= 0 ? "ok" : undefined },
        { label: tx("Margin"), value: percent(totals.margin_bp), sub: params.period === "custom" ? `${params.from} – ${params.to}` : t(params.period ?? "this_month") },
      ]} />
      <div className="grid grid-cols-1 items-start gap-6 min-[1400px]:grid-cols-[minmax(0,1fr)_400px]">
        <Card title={tx("Cost vs revenue, per client")}>
          <Table label={tx("Cost vs revenue, per client")} cols={COLS} width="min-w-[640px]" heads={[tx("Client"), tx("Revenue"), "Azure", "LLM", tx("Server"), tx("Gross profit"), tx("Margin")]}>
            {data.clients.length === 0 && <Quiet>{tx("No client uses the AI Speaking Reviewer yet.")}</Quiet>}
            {data.clients.map((row) => <MoneyRow key={row.client.id} name={row.client.name} row={row} currency={currency} />)}
            {data.unlinked && <MoneyRow name={tx("Not linked to a client")} row={data.unlinked} currency={currency} />}
            <MoneyRow total name={tx("Total")} row={totals} currency={currency} />
          </Table>
          <span className="text-[12px] leading-[1.6] text-t3 ar:text-[12.5px]">{tx("Amounts are in USD. The Azure cost is our estimate, not its invoice. The server cost is split by minutes used. No exchange rate is applied.")}</span>
        </Card>
        <div className="flex flex-col gap-5">
          <Card title={tx("Cost per assessment")}>
            <div className="flex items-baseline gap-2 text-[28px] leading-[1.1] tracking-[-0.03em] text-t1">
              <Amount plain micro={data.cost_per_assessment_micro} currency={currency} places={4} className="font-semibold" unitClassName="text-[17.4px] font-medium" />
              <span className="text-meta leading-[normal] tracking-normal text-t3">{tx("per assessment")}</span>
            </div>
            <span className="text-meta leading-[1.7] text-t2">
              {assessments && used !== null && cost !== null
                ? tx("{cost} of cost over {n} assessments ({m} min at about {s} s each).", { cost: text(cost, currency), n: minutes(assessments * 60_000), m: minutes(used), s: data.seconds_per_assessment === null ? "—" : Math.round(data.seconds_per_assessment) })
                : assessments === 0 ? tx("No assessments in this period.") : "—"}
            </span>
            {taught && (
              <span className="text-meta leading-[1.7] text-t3">
                {tx("Not in this average: {recordings} by teachers, {m} min, {cost}.", { recordings: recordings(taught.count), m: minutes(taught.used_ms), cost: taught.cost_micro === null ? tx("cost not known") : text(taught.cost_micro, currency) })}
              </span>
            )}
          </Card>
          <Card title={tx("GPU readiness")}>
            <div className="flex flex-wrap items-baseline gap-2">
              <Mono className="font-sans text-[28px] font-semibold leading-[1.1] tracking-[-0.03em] text-t1">{gpu.used_ms === null ? "—" : minutes(gpu.used_ms)}</Mono>
              <span className="text-meta text-t3">{tx(wholeMonth ? "of about {n} min break-even" : "min in this period; break-even is about {n} min a month", { n: minutes(gpu.break_even_month_ms) })}</span>
            </div>
            <Meter height={8} percent={gpu.used_ms === null ? 0 : Math.round((gpu.used_ms / gpu.break_even_ms) * 100)} label={tx("GPU readiness")} />
            <div className="flex"><StatusBadge dot className="h-[22px]" tone={gpu.reached ? "blue" : "neutral"}>{tx(gpu.reached === null || gpu.used_ms === null ? "Unknown" : gpu.reached ? "At or above break-even" : "Below break-even")}</StatusBadge></div>
            <Note>{tx("Info only. Below break-even, Azure + Claude costs less than running our own GPU. Nothing changes automatically; the move is decided on total minutes across all clients.")}</Note>
          </Card>
        </div>
      </div>
    </>
  );
}

/** The panel's own words for a period, and "3 clients" with Arabic's plural forms. */
function useCounts() {
  const { t, language } = useT();
  return {
    t: (name: NonNullable<PeriodParams["period"]>) => { const word = t(`period.${name}` as const); return language === "en" ? word.toLowerCase() : word; },
    recordings: (n: number) => { const shown = n.toLocaleString("en"); return language === "en" ? `${shown} ${n === 1 ? "recording" : "recordings"}` : n === 1 ? "تسجيل واحد" : n === 2 ? "تسجيلين" : `${shown} ${n % 100 >= 3 && n % 100 <= 10 ? "تسجيلات" : "تسجيل"}`; },
    tc: (n: number) => language === "en" ? `${n} ${n === 1 ? "client" : "clients"}` : n === 1 ? "عميل واحد" : n === 2 ? "عميلين" : `${n} ${n >= 3 && n <= 10 ? "عملاء" : "عميل"}`,
  };
}

function MoneyRow({ name, row, currency, total }: { name: string; row: AiMoneyRow; currency: string; total?: boolean }) {
  const cost = total ? "text-[13px] font-bold text-t1" : "text-[13px] text-t2";
  const unit = "text-[11px] font-medium";
  return (
    <Row cols={COLS} className={total ? "min-h-[52px] bg-blue-tint" : "min-h-[52px]"}>
      <Cell><ClientName strong={total}>{name}</ClientName></Cell>
      <Cell><Amount micro={row.revenue_micro} currency={currency} className={total ? cost : "text-[13px] text-t1"} unitClassName={unit} /></Cell>
      <Cell><Amount micro={row.azure_micro} currency={currency} className={cost} unitClassName={unit} /></Cell>
      <Cell><Amount micro={row.llm_micro} currency={currency} className={cost} unitClassName={unit} /></Cell>
      <Cell><Amount micro={row.server_micro} currency={currency} className={cost} unitClassName={unit} /></Cell>
      <Cell><Amount micro={row.profit_micro} currency={currency} className={total ? cost : "text-[13px] font-semibold text-t1"} unitClassName={unit} /></Cell>
      <Cell><Mono className={cost}>{percent(row.margin_bp)}</Mono></Cell>
    </Row>
  );
}
