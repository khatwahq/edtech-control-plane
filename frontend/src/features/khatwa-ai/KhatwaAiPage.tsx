import { useSearchParams } from "react-router";

import { PeriodFilter } from "@/components/ui/period-filter";
import { UnderlineTab, UnderlineTabs, UnderlineTabsContent, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { usePeriodParams } from "@/lib/period";

import { ClientsTab } from "./ClientsTab";
import { MoneyTab } from "./MoneyTab";
import { ProvidersTab } from "./ProvidersTab";
import { useAiText } from "./text";

const TABS = ["clients", "money", "providers"] as const;
type Tab = (typeof TABS)[number];
const LABEL: Record<Tab, string> = { clients: "Clients", money: "Money", providers: "Providers" };
const PANEL = "flex flex-col gap-6 focus-visible:outline-none";

/**
 * Khatwa AI: the AI Speaking Reviewer's clients, money and providers (boards Screen 63 to 65). The tab is in the URL
 * (?tab=), and so is the period of the Money tab.
 */
export function KhatwaAiPage() {
  const { tx } = useAiText();
  const [search, setSearch] = useSearchParams();
  const period = usePeriodParams();
  const asked = search.get("tab") as Tab | null;
  const tab = asked && TABS.includes(asked) ? asked : "clients";
  // this month is what the Money board shows, so it is the page's own choice when the URL holds none
  const choice = period.choice.name === "default" ? { ...period.choice, name: "this_month" as const } : period.choice;

  function open(next: string) {
    setSearch((current) => {
      const params = new URLSearchParams(current);
      if (next === "clients") params.delete("tab");
      else params.set("tab", next);
      return params;
    }, { replace: true });
  }

  return (
    <UnderlineTabs value={tab} onValueChange={open} className="flex flex-col gap-6 [line-height:normal]">
      <div className="flex flex-col gap-3.5">
        <div className="flex flex-wrap items-center gap-3.5">
          <h1 className="m-0 text-[28px] font-semibold !leading-[1.3] text-t1 en:tracking-[-0.03em] ar:text-[26px]">AI Speaking Reviewer</h1>
          <span dir="ltr" className="text-[12.5px] text-t3 ar:text-[13px]">Khatwa AI · V1</span>
          {/* 32 px, so the title line keeps the board's height */}
          {tab === "money" && <PeriodFilter variant="select" value={choice} onChange={period.setChoice} className="ms-auto justify-end [&_button]:h-8 [&_button]:text-[13px]" />}
        </div>
        <UnderlineTabsList aria-label="AI Speaking Reviewer">
          {TABS.map((name) => <UnderlineTab key={name} value={name} className="h-[42px] px-0">{tx(LABEL[name])}</UnderlineTab>)}
        </UnderlineTabsList>
      </div>
      <UnderlineTabsContent value="clients" className={PANEL}><ClientsTab /></UnderlineTabsContent>
      <UnderlineTabsContent value="money" className={PANEL}><MoneyTab params={period.params.period ? period.params : { period: "this_month" }} /></UnderlineTabsContent>
      <UnderlineTabsContent value="providers" className={PANEL}><ProvidersTab /></UnderlineTabsContent>
    </UnderlineTabs>
  );
}
