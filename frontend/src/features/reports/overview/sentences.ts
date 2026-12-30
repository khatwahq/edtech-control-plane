import { formatRelativeIn } from "@/lib/datetime";
import type { FilledText } from "@/pages/designV2/useBoardText";

import { HEALTH_REPORT_PATH } from "../paths";
import type { AttentionItem, Left, OverviewReport } from "../reportsApi";
import { daysSince, sinceText } from "../health/words";
import { CLIENTS, counted, countText, DAYS, DEMOS, LEADS, moneyText, percentOf, SERVERS } from "../words";

type Language = "en" | "ar";
export interface Told { key: string; tone: "bad" | "warn"; title: string; detail: string; to: string }

const LATE: Parameters<typeof counted>[2] = { en: ["invoice is late", "invoices are late"], ar: ["فاتورة واحدة متأخرة", "فاتورتين متأخرين", "فواتير متأخرة", "فاتورة متأخرة"] };

/** "a", "a, and b", "a, b, and 3 more": the first two are named. In Arabic a word follows «و»: it never touches a name or a number. `another`: "one more" of what is counted. */
function named(parts: string[], count: number, language: Language, fill: FilledText, another = "واحد كمان"): string {
  const shown = parts.slice(0, 2);
  const rest = count - shown.length;
  if (language === "ar" && (rest === 1 || rest === 2)) return `${shown.join("، ")}، و${rest === 1 ? another : "اتنين كمان"}`;
  const all = rest > 0 ? [...shown, fill("{n} more", { n: rest })] : shown;
  return all.length < 2 ? all.join("") : `${all.slice(0, -1).join(language === "ar" ? "، " : ", ")}${language === "ar" ? "، وكمان " : ", and "}${all.at(-1)}`;
}

/** An amount with what has no exchange rate beside it. Pounds of zero are left out when something else came in. */
export function amountText(minor: number, left: Left[], language: Language): string {
  const others = left.map((one) => moneyText(one.amount_minor, language, one.currency));
  return [...(minor !== 0 || others.length === 0 ? [moneyText(minor, language)] : []), ...others].join(" + ");
}

/** One line for each kind of thing that needs a person: what it is, who, and where to act on it. */
export function attentionText(item: AttentionItem, asOf: string, query: string, now: string | Date, language: Language, fill: FilledText): Told {
  const one = item.count === 1;
  const health = (client: string) => {
    const params = new URLSearchParams(query);
    if (client) params.set("client", client);
    return `${HEALTH_REPORT_PATH}${params.size ? `?${params}` : ""}`;
  };
  const clients = counted(item.count, language, CLIENTS);
  switch (item.code) {
    case "losing_students": {
      const first = item.rows[0]!;
      const drop = (bp: number) => percentOf(Math.abs(bp));
      return {
        key: item.code, tone: "bad", to: health(one ? first.client.id : ""),
        title: one ? fill("{client} is losing students", { client: first.client.name }) : fill("{clients} are losing students", { clients }),
        detail: one ? fill("Active students fell {p} in 30 days", { p: drop(first.growth_bp) }) : named(item.rows.map((row) => fill("{client} fell {p}", { client: row.client.name, p: drop(row.growth_bp) })), item.count, language, fill),
      };
    }
    case "invoice_late": {
      const first = item.rows[0]!;
      const amount = (row: typeof first) => one ? fill("{client} · {amount}", { client: row.client.name, amount: amountText(row.amount_minor, row.without_rate, language) })
        : fill("{client} · {number} · {amount}", { client: row.client.name, number: row.invoice, amount: amountText(row.amount_minor, row.without_rate, language) });
      return {
        key: item.code, tone: "bad", to: one ? `/finance/invoices?search=${encodeURIComponent(first.invoice)}` : "/finance/invoices?state=late",
        title: one ? fill("Invoice {number} is {days} late", { number: first.invoice, days: counted(first.days, language, DAYS) }) : fill("{invoices}, the oldest by {days}", { invoices: counted(item.count, language, LATE), days: counted(first.days, language, DAYS) }),
        detail: named(item.rows.map(amount), item.count, language, fill, "واحدة كمان"),
      };
    }
    case "no_report":
      return {
        key: item.code, tone: "warn", to: health(one ? item.rows[0]!.client.id : ""),
        title: one ? fill("{client} sent no report", { client: item.rows[0]!.client.name }) : fill("{clients} sent no report", { clients }),
        detail: named(item.rows.map((row) => {
          const since = row.last_report ? sinceText(daysSince(row.last_report, asOf), language, fill) : null;
          if (one) return since ? fill("The last one came {since}", { since }) : fill("It never sent one");
          return since ? fill("{client} ({since})", { client: row.client.name, since }) : fill("{client} never", { client: row.client.name });
        }), item.count, language, fill),
      };
    case "backup": {
      const good = (at: string | null) => (at ? fill("last good backup {since}", { since: formatRelativeIn(at, now, language) }) : fill("no good backup is recorded"));
      const first = item.rows[0]!;
      return {
        key: item.code, tone: "warn", to: one ? `/fleet/servers/${encodeURIComponent(first.server.id)}/status` : "/fleet/status",
        title: one ? fill("The backup of {server} has a problem", { server: first.server.label }) : fill("{servers} have a backup problem", { servers: counted(item.count, language, SERVERS) }),
        detail: one ? sentenceCase(good(first.last_ok_at)) : named(item.rows.map((row) => fill("{server}: {backup}", { server: row.server.label, backup: good(row.last_ok_at) })), item.count, language, fill),
      };
    }
  }
}
const sentenceCase = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export interface Line { key: string; mark: "good" | "warn" | "info"; text: string }

/** What changed in the last 7 days, one sentence for each fact the server gave. Nothing here is a guess: no fact, no sentence. `oneClient`: only one is asked for, so none has "the most". */
export function weekLines(week: OverviewReport["week"], oneClient: boolean, language: Language, fill: FilledText): Line[] {
  const lines: Line[] = [];
  const { collected, students, few_active: few, sales } = week;
  if (!collected.hidden) {
    const [a, b] = collected.rows;
    const amount = amountText(collected.amount_minor, collected.without_rate, language);
    lines.push(!a ? { key: "collected", mark: "info", text: fill("No money came in.") }
      : { key: "collected", mark: "good", text: collected.clients === 1 ? fill("We collected {amount} from {a}.", { amount, a: a.client.name })
        : collected.clients === 2 && b ? fill("We collected {amount} from {a} and {b}.", { amount, a: a.client.name, b: b.client.name })
          : fill("We collected {amount} from {clients}, the most from {a}.", { amount, clients: counted(collected.clients, language, CLIENTS), a: a.client.name }) });
  }
  if (students.change !== null) {
    const n = countText(Math.abs(students.change));
    const [a, b] = students.most.map((row) => row.client.name);
    const who = !a || oneClient ? "." : b ? fill(", the most at {a} and {b}.", { a, b }) : fill(", the most at {a}.", { a });
    lines.push(students.change === 0 ? { key: "students", mark: "info", text: fill("The number of active students did not change.") }
      : { key: "students", mark: students.change > 0 ? "good" : "warn", text: `${students.change > 0 ? fill("Active students rose by {n}", { n }) : fill("Active students fell by {n}", { n })}${who}` });
  }
  for (const row of few.slice(0, 2)) lines.push({ key: `few-${row.client.id}`, mark: "warn", text: fill("Few students of {client} open it: only {p} were active in the week.", { client: row.client.name, p: percentOf(row.active_share_bp) }) });
  if (!sales.hidden) {
    const demos = sales.demos_booked === 0 ? fill("No demo was booked") : fill("{demos} booked", { demos: counted(sales.demos_booked, language, DEMOS) });
    const won = sales.won > 0 ? fill(", we won {leads}", { leads: counted(sales.won, language, LEADS) }) : "";
    const lost = sales.lost > 0 ? fill(", and we lost {leads}.", { leads: counted(sales.lost, language, LEADS) }) : fill(", and we lost no lead.");
    lines.push({ key: "sales", mark: "info", text: `${demos}${won}${lost}` });
  }
  return lines;
}
