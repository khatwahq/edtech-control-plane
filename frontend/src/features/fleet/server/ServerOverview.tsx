import { Link } from "react-router";
import { ExternalLink } from "lucide-react";
import type { ReactNode } from "react";

import { StatusBadge } from "@/components/ui/status-badge";
import { currencyWord } from "@/features/finance/expenses/expenseMath";
import { useT } from "@/i18n";
import { formatInstantDayIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { SoonButton } from "../ClientsBoard";
import { clientPagePath } from "../clientPath";
import { Card } from "../hub/parts";
import { amountOf, certificateOf, specsOf } from "../serversBoardData";
import { CheckLine, Line, Lines, type Mark, Missing, Value, Words } from "./pieces";
import type { ServerPageData } from "./serverPageApi";
import { isRecent, lasted, regionText, sizeOf } from "./serverWords";
import { useWhen } from "./useWhen";

const ROLES: Record<string, string> = { live: "Production", uat: "Staging" };
/** Amber from here on, red from the alert's critical limit. */
const HIGH = 70, FULL = 90;

export function Identity({ data, action }: { data: ServerPageData; action?: ReactNode }) {
  const tx = useBoardText();
  const { language } = useT();
  const { server, provider, cost } = data;
  const plan = provider?.product_name ?? server.plan;
  const specs = specsOf({ vcpu: server.vcpu ?? provider?.vcpu ?? null, ram_mb: server.ram_mb ?? provider?.ram_mb ?? null, disk_gb: server.disk_gb ?? (provider?.disk_mb ? Math.round(provider.disk_mb / 1024) : null) });
  const region = provider?.region_name ?? server.region;
  const instance = provider?.instance_id ?? server.provider_ref;
  const uptime = server.uptime_s;
  return (
    <Card title={tx("Identity")} action={action}>
      <Lines>
        <Line label={tx("Label · section")}><Value>{server.label}</Value></Line>
        <Line label={tx("Hostname")}>{server.hostname ? <Value>{server.hostname}</Value> : <Missing>Not collected yet</Missing>}</Line>
        <Line label={tx("IP address")}>{server.address ? <Value>{server.address}</Value> : <Missing />}</Line>
        <Line label={tx("Provider's server ID")}>{instance ? <Value>{instance}</Value> : <Missing />}</Line>
        <Line label={tx("Plan")}>{plan || specs ? <>{plan && <Words><span dir="auto">{plan}</span></Words>}{specs && <Mono className="whitespace-normal text-[12px] text-t3">{specs}</Mono>}</> : <Missing />}</Line>
        <Line label={tx("Region")}>{region ? <Words><span dir="auto">{regionText(region, language)}</span></Words> : <Missing />}</Line>
        <Line label={tx("Operating system")}>{server.reported_os ?? server.os ? <Words><span dir="auto">{server.reported_os ?? server.os}</span></Words> : <Missing />}</Line>
        <Line label={tx(provider?.created_date ? "Created on" : "Added to the panel")}><span className="text-[13px] text-t1">{formatInstantDayIn(provider?.created_date ?? server.added_at, language)}</span></Line>
        {cost !== undefined && <Line label={tx("Monthly cost")}>{cost ? <>{language === "ar" ? <Words>{`${cost.monthly} ${currencyWord(cost.currency, language)}`}</Words> : <Value>{`${cost.currency} ${cost.monthly}`}</Value>}<span className="text-[12.5px] text-t2">{tx("/ mo")}</span></> : <Missing />}</Line>}
        <Line label={tx("Client")}>{server.client_id ? <Link to={clientPagePath(server.client_id)} className="inline-flex items-center gap-1 text-[13px] font-medium text-primary-text hover:underline"><span dir="auto">{server.client_name}</span><ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3" /></Link> : <Missing>No client</Missing>}</Line>
        <Line label={tx("Role · section")}>{server.client_stage && ROLES[server.client_stage] ? <StatusBadge>{tx(ROLES[server.client_stage]!)}</StatusBadge> : <span className="text-t3">—</span>}</Line>
        <Line label={tx("Domains on it")}>{server.domains.length ? server.domains.map((domain) => <Mono key={domain} className="whitespace-normal break-all text-[12.5px] text-t2">{domain}</Mono>) : <Missing />}</Line>
        <Line label={tx("SSH host key")}>{server.ssh_host_key_fingerprint ? <Mono className="select-all whitespace-normal break-all text-[12px] text-t2">{server.ssh_host_key_fingerprint}</Mono> : <Missing />}</Line>
        <Line label={tx("Monitoring agent")}>{server.agent_version ? <Mono className="text-[12.5px] text-t2">{server.agent_version}</Mono> : <Missing>Not collected yet</Missing>}</Line>
        <Line label={tx("Uptime")}>{uptime === null ? <Missing>Not reported</Missing> : <Words>{lasted(uptime, language)}</Words>}</Line>
      </Lines>
    </Card>
  );
}

function Bar({ name, amount, percent, note, warn }: { name: string; amount?: string; percent: number | null; note?: string; warn?: boolean }) {
  const { language } = useT();
  const tone = percent === null ? "" : percent >= FULL ? "bad" : warn || percent >= HIGH ? "warn" : "";
  return (
    <div className="flex flex-col gap-[7px]">
      <div className="flex items-baseline gap-2">
        <span className="text-[13.5px] font-medium text-t1">{name}</span>
        <span className="ms-auto inline-flex items-baseline gap-1.5">
          {amount && (language === "ar" && !/[A-Z]/.test(amount) ? <span className="text-[13px] font-medium text-t1">{amount}</span> : <Mono className="text-[13px] font-medium text-t1">{amount}</Mono>)}
          <Mono className={cn("text-[12.5px]", tone === "bad" ? "text-bad" : tone === "warn" ? "text-warn-text" : "text-t2")}>{percent === null ? "—" : `${Math.round(percent)}%`}</Mono>
        </span>
      </div>
      <span role="progressbar" aria-label={name} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent === null ? undefined : Math.round(percent)} className="block h-2 w-full overflow-hidden rounded-lg bg-track">
        <span className={cn("block h-2 rounded-lg", tone === "bad" ? "bg-bad" : tone === "warn" ? "bg-warning" : "bg-primary")} style={{ width: `${Math.min(100, Math.max(0, percent ?? 0))}%` }} />
      </span>
      {note && <span className="text-[12px] text-t3">{note}</span>}
    </div>
  );
}

const GB = 2 ** 30;
const pair = (used: number, total: number) => `${Number((used / GB).toFixed(1))} / ${Number((total / GB).toFixed(1))} GB`;

export function Resources({ data }: { data: ServerPageData }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const { cpu, memory, disk, reported_at } = data.resources;
  const { forecast } = disk;
  const loads = [cpu.load1, cpu.load5, cpu.load15];
  const outlook = forecast.status === "passed" ? fill("Already past {n}%.", { n: forecast.threshold_pct })
    : forecast.status === "growing" && forecast.days !== null ? fill("Passes {n}% in about {days} at this pace.", { n: forecast.threshold_pct, days: amountOf(forecast.days, "day", language) })
      : forecast.status === "not_growing" ? tx("Not growing at the pace of the last month.") : undefined;
  return (
    <Card title={tx("Resources")}>
      {!reported_at ? <p className="m-0 text-[12.5px] leading-[1.6] text-t3">{tx("This server has not reported yet, so there is nothing to show.")}</p> : (
        <div className="flex flex-col gap-[18px]">
          <Bar name={tx("CPU")} percent={cpu.used_pct} amount={cpu.cores === null ? undefined : coresOf(cpu.cores, language)} note={loads.every((load) => load !== null) ? fill("Load {a} · {b} · {c} (1, 5, 15 min)", { a: loads[0]!.toFixed(2), b: loads[1]!.toFixed(2), c: loads[2]!.toFixed(2) }) : undefined} />
          <Bar name={tx("RAM")} percent={memory.used_bytes !== null && memory.total_bytes ? (100 * memory.used_bytes) / memory.total_bytes : null}
            amount={memory.used_bytes !== null && memory.total_bytes ? pair(memory.used_bytes, memory.total_bytes) : undefined}
            note={memory.used_bytes !== null && memory.total_bytes ? fill("Free {size}", { size: sizeOf(memory.total_bytes - memory.used_bytes) }) : undefined} />
          <Bar name={tx("Disk")} percent={disk.used_pct_max} warn={forecast.status === "passed"} amount={disk.fullest_used_bytes !== null && disk.fullest_total_bytes ? pair(disk.fullest_used_bytes, disk.fullest_total_bytes) : undefined} note={outlook} />
          <div className="flex items-baseline gap-2"><span className="text-[13.5px] font-medium text-t1">{tx("Bandwidth this month")}</span><span className="ms-auto"><Missing>Not collected yet</Missing></span></div>
        </div>
      )}
    </Card>
  );
}

function coresOf(n: number, language: "en" | "ar"): string {
  if (language !== "ar") return `${n} ${n === 1 ? "core" : "cores"}`;
  return n === 1 ? "نواة واحدة" : n === 2 ? "نواتين" : `${n} ${n <= 10 ? "أنوية" : "نواة"}`;
}

export function HealthChecks({ data }: { data: ServerPageData }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const when = useWhen();
  const { platform, reports, backup } = data.health;
  const since = (at: string) => lasted((new Date(data.now).getTime() - new Date(at).getTime()) / 1000, language);
  const version = platform.reported_version ?? platform.installed_version;
  const cert = data.certificate;
  const days = certificateOf(cert.days_left, language);
  const expired = cert.days_left !== null && cert.days_left < 0;
  const checked = isRecent(platform.checked_at, data.now);
  const backupAge = backup.last_ok ? (new Date(data.now).getTime() - new Date(backup.last_ok.stamp).getTime()) / 3_600_000 : null;
  const rows: { mark: Mark; name: string; text: string; action?: ReactNode }[] = [
    {
      name: tx("Platform"), mark: platform.answering === null || !checked ? "none" : platform.answering ? "ok" : "bad",
      text: platform.answering === null ? tx("Not checked yet.") : !checked ? fill("Not known now: the last check was {when}.", { when: when(platform.checked_at) }) : !platform.answering ? fill("Not answering at the last check, {when}.", { when: when(platform.checked_at) })
        : platform.response_ms === null ? tx("Answering.") : version ? fill("Running {version} and answering in {ms} ms", { version, ms: Math.round(platform.response_ms) }) : fill("Answering in {ms} ms", { ms: Math.round(platform.response_ms) }),
    },
    {
      name: tx("Reports"), mark: !reports.last_received_at ? "none" : reports.fresh ? "ok" : "warn",
      text: !reports.last_received_at ? tx("No report was ever received.") : reports.fresh ? tx("Arriving on time.") : fill("Nothing received for {time}", { time: since(reports.last_received_at) }),
      action: reports.last_received_at && !reports.fresh ? <SoonButton size="compact">{tx("Restart reporting")}</SoonButton> : undefined,
    },
    {
      name: tx("Backups"), mark: !backup.last_ok ? "none" : backupAge! > 36 ? "warn" : "ok",
      text: !backup.last_ok ? tx("No good backup was reported yet.") : backup.last_ok.size_bytes === null ? when(backup.last_ok.stamp) : `${when(backup.last_ok.stamp)}${language === "ar" ? "،" : ","} ${sizeOf(backup.last_ok.size_bytes)}`,
    },
    {
      name: tx("Certificate"), mark: expired || cert.error ? "bad" : days.tone === "none" ? "none" : days.tone,
      // an expired certificate is itself a failed check, so the date is said before the failure
      text: expired ? tx("It has expired.") : cert.error ? tx("The last check could not read it.") : cert.days_left === null ? tx("Not checked yet.") : fill(cert.names_missing?.length ? "Expires {in}. It does not cover every domain." : "Expires {in}.", { in: days.text }),
      action: days.tone === "warn" || days.tone === "bad" ? <SoonButton size="compact">{tx("Renew now")}</SoonButton> : undefined,
    },
  ];
  return <Card title={tx("Health checks")}><ul className="m-0 flex list-none flex-col p-0">{rows.map((row) => <CheckLine key={row.name} {...row} />)}</ul></Card>;
}
