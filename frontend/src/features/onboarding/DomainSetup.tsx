import { Loader2 } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useId, useState } from "react";
import { useDispatch } from "react-redux";

import { serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { type Server, useGetClientQuery, useGetServersQuery, useUpdateClientMutation } from "@/features/fleet/fleetApi";
import { isOwner } from "@/features/fleet/hostRules";
import { useT } from "@/i18n";
import { api } from "@/lib/api/api";
import { formatExactIn } from "@/lib/datetime";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type DomainAction, type DomainState, type PlanItem, useConfirmRealIpMutation, useDomainStepMutation, useGetDomainQuery } from "./domainApi";
import { useFollow, useSend } from "./setupHooks";
import { Note, Problem, Typed, Whole } from "./setupParts";
import { domainWords, looksLikeDomain } from "./wizardSteps";

const MANAGE = "clients.domain.manage";

function Part({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return <section aria-labelledby={id} className="flex flex-col gap-3.5 rounded-xl border border-line px-4 py-4"><h3 id={id} className="m-0 text-[14px] font-medium text-t1">{title}</h3>{children}</section>;
}

/** Board state 1: the domain's name, saved on the client. */
function NameForm({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const id = useId();
  const { currentData: client } = useGetClientQuery(clientId);
  const [typed, setTyped] = useState("");
  const [update, updating] = useUpdateClientMutation();
  const dispatch = useDispatch();
  const [send, error] = useSend();
  const name = typed.trim().toLowerCase();
  const good = looksLikeDomain(name) && !name.startsWith("www.");
  const submit = (event: FormEvent) => { event.preventDefault(); if (good && client && !updating.isLoading) void send(async () => { const result = await update({ id: clientId, version: client.version, domain: name }); if (!result.error) dispatch(api.util.invalidateTags(["Onboarding"])); return result; }); };
  return (
    <form onSubmit={submit} aria-label={tx("Type the domain")} className="flex flex-col gap-3">
      <div className="flex max-w-[420px] flex-col gap-1.5">
        <label htmlFor={id} className="text-[12.5px] font-medium text-t2">{tx("Client domain")}</label>
        <Input id={id} dir="ltr" autoComplete="off" spellCheck={false} maxLength={253} placeholder="name.com" value={typed} aria-invalid={Boolean(name) && !good} aria-describedby={`${id}-hint`} onChange={(event) => setTyped(event.target.value)} />
        <p id={`${id}-hint`} className={`m-0 text-[12.5px] ${name && !good ? "text-bad" : "text-t3"}`}>{tx(name && !good ? "Type only the domain name, like name.com" : "The name only, with no https:// and no www.")}</p>
      </div>
      <Problem error={error} />
      <div><Button type="submit" disabled={!good || !client || updating.isLoading}>{tx("Save the domain")}</Button></div>
    </form>
  );
}

/** What the domain needs when the panel does not do it: the four names, by hand. */
function ByHand({ domain, server }: { domain: string; server?: Server }) {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-1.5 text-[13px] text-t2"><p className="m-0">{tx("These four names must point at the server:")}</p>
      <ul dir="ltr" className="m-0 flex list-none flex-col gap-0.5 rounded-lg bg-soft px-3 py-2.5">{["", "www.", "dashboard.", "api."].map((part) => <li key={part}><Mono className="select-all whitespace-normal break-all text-[12.5px] text-t1">{part}{domain}</Mono></li>)}</ul>
      {server?.address && <p className="m-0">{tx("The server's address")} <Mono className="select-all text-[12.5px] text-t1">{server.address}</Mono></p>}</div>
  );
}

/** Board states 3 and 4. The records and the domain's email come first: after the change only Cloudflare answers. */
function Nameservers({ state, act }: { state: DomainState; act: ReactNode }) {
  const tx = useBoardText();
  const { language } = useT();
  const { name_servers: names, checked_at: at, next_check_at: next } = state.zone;
  return (
    <Part title={tx("Change the nameservers")}>
      <Note tone="warn" title={tx("Before you change them")}>{tx("Copy every other record the domain already has into Cloudflare, email above all. After the change only Cloudflare's records answer, and email that was not copied stops.")}</Note>
      <div className="flex flex-col gap-1.5"><p className="m-0 text-[12.5px] font-medium text-t2">{tx("Your two nameservers")}</p>{names.map((name) => <Whole key={name}>{name}</Whole>)}</div>
      <ol className="m-0 flex list-decimal flex-col gap-1 ps-5 text-[13px] leading-[1.6] text-t2">
        {["Log in to the company where the domain was bought. If DNSSEC is on there, turn it off.", "Find the domain, then the part called Nameservers (sometimes DNS).", "Delete the old ones and paste these two instead.", "Save, then come back here. The panel checks by itself."].map((line) => <li key={line}>{tx(line)}</li>)}
      </ol>
      <p className="m-0 text-[12.5px] leading-[1.6] text-t3">{tx("This can take a few minutes, sometimes up to a day. You can leave this page: the panel keeps checking and tells you in the Inbox when it is connected.")}</p>
      {(at || next) && <p className="m-0 text-[12.5px] text-t3">{at && <>{tx("Last checked")} {formatExactIn(at, language)}</>}{at && next && " · "}{next && <>{tx("next check")} {formatExactIn(next, language)}</>}</p>}
      {act}
    </Part>
  );
}

/** Records that are already there and differ: each one is replaced only when ticked. */
function Differences({ plan, picked, onPick }: { plan: PlanItem[]; picked: string[]; onPick: (ref: string, on: boolean) => void }) {
  const tx = useBoardText();
  const id = useId();
  const asks = plan.filter((item) => item.action === "confirm");
  const manual = plan.filter((item) => item.action === "manual");
  const now = (item: PlanItem) => item.current.map((record) => `${record.type} ${record.content}`).join(", ");
  return (
    <>
      {asks.length > 0 && (
        <fieldset className="m-0 flex flex-col gap-2 border-0 p-0"><legend className="mb-1.5 p-0 text-[13px] text-t2">{tx("These names already have another record. Tick the ones the panel may replace:")}</legend>
          {asks.map((item) => (
            <div key={item.ref} className="flex items-start gap-2.5 text-[13px]"><Checkbox id={`${id}-${item.ref}`} className="mt-0.5" checked={picked.includes(item.ref)} onCheckedChange={(value) => onPick(item.ref, value === true)} />
              <label htmlFor={`${id}-${item.ref}`} className="min-w-0"><Mono className="block whitespace-normal break-all text-[12.5px] text-t1">{item.name}</Mono><span className="block text-t3">{tx("Now")} <Mono className="whitespace-normal break-all text-[12px]">{now(item)}</Mono></span><span className="block text-t3">{tx("New · section")} <Mono className="whitespace-normal break-all text-[12px]">{`${item.type} ${item.content}`}</Mono></span></label></div>
          ))}
        </fieldset>
      )}
      {manual.length > 0 && <Note tone="warn" title={tx("Some names have more than one record")}>{tx("The panel does not choose between them. Leave one record for each on Cloudflare's own site, then try again:")}<ul className="m-0 list-none p-0">{manual.map((item) => <li key={item.name}><Mono className="whitespace-normal break-all text-[12.5px]">{item.name}</Mono></li>)}</ul></Note>}
    </>
  );
}

function RealIp({ clientId, server }: { clientId: string; server: Server }) {
  const tx = useBoardText();
  const [typed, setTyped] = useState("");
  const [confirm, confirming] = useConfirmRealIpMutation();
  const [send, error] = useSend();
  const submit = (event: FormEvent) => { event.preventDefault(); if (typed.trim() === server.label && !confirming.isLoading) void send(() => confirm({ clientId, server: server.id, label: typed.trim() })); };
  return (
    <details className="rounded-lg bg-soft px-3.5 py-3 text-[13px] text-t2"><summary className="cursor-pointer font-medium text-t1">{tx("For a technical person: the visitor's address")}</summary>
      <form onSubmit={submit} aria-label={tx("Confirm the server's nginx")} className="mt-3 flex flex-col gap-3"><p className="m-0 leading-[1.6]">{tx("Confirm only after the platform's Cloudflare real-IP file is installed in this server's nginx and nginx was reloaded. Without it every visitor counts as one, and the platform blocks them all.")}</p>
        <Typed label={server.label} value={typed} onChange={setTyped} /><Problem error={error} />
        <div><Button type="submit" variant="secondary" disabled={typed.trim() !== server.label || confirming.isLoading}>{tx("It is installed")}</Button></div></form></details>
  );
}

function Records({ state }: { state: DomainState }) {
  const tx = useBoardText();
  if (!state.records.length) return null;
  return (
    <ul aria-label={tx("Records the panel wrote")} className="m-0 flex list-none flex-col rounded-lg border border-line p-0">
      {state.records.map((record) => <li key={`${record.type} ${record.name}`} className="flex flex-wrap items-center gap-x-3 gap-y-0.5 border-t border-line px-3.5 py-2 first:border-t-0"><span className="flex min-w-0 flex-col items-start"><Mono className="whitespace-normal break-all text-[12.5px] text-t1">{record.name}</Mono><Mono className="whitespace-normal break-all text-[12px] text-t3">{`${record.type} ${record.content}`}</Mono></span><span className="ms-auto text-[12.5px] text-t3 max-[640px]:ms-0 max-[640px]:w-full">{tx(record.proxied ? "Through Cloudflare" : "Straight to the server")}</span></li>)}
    </ul>
  );
}

/** The parts after the domain is on Cloudflare: records, nameservers, and going through Cloudflare. */
function OnCloudflare({ clientId, state, server, seesServers, manage }: { clientId: string; state: DomainState; server?: Server; seesServers: boolean; manage: boolean }) {
  const tx = useBoardText();
  const owner = isOwner(useMe());
  const settings = useId();
  const [picked, setPicked] = useState<string[]>([]);
  const [zoneToo, setZoneToo] = useState(false);
  const [step, stepping] = useDomainStepMutation();
  const [send, error] = useSend();
  const [last, setLast] = useState<DomainAction | null>(null);
  const busy = state.step_state === "queued" || state.step_state === "running" || stepping.isLoading;
  const active = state.zone.status === "active";
  const asked = !busy && ["needs_confirmation", "needs_zone_confirmation"].includes(state.error);
  const run = (action: DomainAction) => {
    setLast(action);
    const confirm = picked.filter((ref) => state.plan.some((item) => item.ref === ref));
    void send(() => step({ clientId, action, body: server && (action === "records" || action === "proxy") ? { server: server.id, confirm, ...(action === "proxy" ? { confirm_zone_settings: zoneToo } : {}) } : undefined }));
  };
  const differences = (action: DomainAction) => asked && state.step === action && <Differences plan={state.plan} picked={picked} onPick={(ref, on) => setPicked((list) => (on ? [...list, ref] : list.filter((one) => one !== ref)))} />;
  const refused = (...actions: DomainAction[]) => last !== null && actions.includes(last) && <Problem error={error} />;
  const blockers = state.proxy_blockers ?? [];
  const proxied = state.records.some((record) => record.proxied);
  return (
    <>
      <Part title={tx("The four names")}>
        <p className="m-0 text-[13px] leading-[1.6] text-t2">{tx("The panel makes the records of the domain, www, dashboard and api, and points them at the server. It never touches any other record.")}</p>
        <Records state={state} />
        {differences("records")}
        {!server && <p className="m-0 text-[13px] text-t3">{tx(seesServers ? "Confirm the server first: the records need its address and its fingerprint." : "Writing the records needs the permission to see servers.")}</p>}
        {refused("records")}
        {manage && server && <div><Button type="button" variant={state.records.length && !asked ? "secondary" : "default"} disabled={busy} onClick={() => run("records")}>{tx(state.records.length ? "Write the records again" : "Write the records")}</Button></div>}
      </Part>
      {!active && <Nameservers state={state} act={<>{refused("check")}{manage && <div><Button type="button" variant="secondary" disabled={busy} onClick={() => run("check")}>{tx("Check now")}</Button></div>}</>} />}
      {active && (
        <Part title={tx("Through Cloudflare")}>
          <p className="m-0 text-[13px] leading-[1.6] text-t2">{tx("Visitors reach the site through Cloudflare, encrypted all the way to the server. The API and signed-in pages are never kept there. The api name stays straight to the server, because large videos are uploaded to it.")}</p>
          {proxied && state.ssl_strict && state.cache_rule && <Note tone="ok" title={tx("The site goes through Cloudflare.")}>{tx("SSL is Full (strict), and the API and signed-in pages are not cached.")}</Note>}
          {!proxied && blockers.length > 0 && <Note tone="warn" title={tx("Not possible yet. The domain works without it.")}><ul className="m-0 list-disc ps-5">{blockers.map(({ code }) => <li key={code}>{tx(domainWords(code))}</li>)}</ul></Note>}
          {!proxied && owner && server && server.status !== "planned" && blockers.some(({ code }) => code === "real_ip_unconfirmed") && <RealIp clientId={clientId} server={server} />}
          {differences("proxy")}
          {asked && state.step === "proxy" && state.error === "needs_zone_confirmation" && <div className="flex items-start gap-2.5 text-[13px] text-t1"><Checkbox id={settings} className="mt-0.5" checked={zoneToo} onCheckedChange={(value) => setZoneToo(value === true)} /><label htmlFor={settings}>{tx("Change the SSL mode of the whole domain, other sites on it included.")}</label></div>}
          {refused("proxy", "unproxy")}
          {manage && server && <div className="flex flex-wrap gap-2">{!proxied && <Button type="button" variant="secondary" disabled={busy || blockers.length > 0} onClick={() => run("proxy")}>{tx("Send visitors through Cloudflare")}</Button>}{proxied && <Button type="button" variant="ghost" disabled={busy} onClick={() => run("unproxy")}>{tx("Go back to straight to the server")}</Button>}<Button type="button" variant="ghost" disabled={busy} onClick={() => run("check")}>{tx("Check now")}</Button></div>}
          {refused("check")}
        </Part>
      )}
    </>
  );
}

const WAITS: Record<DomainAction, string> = { zone: "Adding the domain to Cloudflare…", check: "Asking Cloudflare…", records: "Writing the records…", proxy: "Sending visitors through Cloudflare…", unproxy: "Going back to straight to the server…" };

/**
 * The wizard's domain step (board Screen 49) on a client's Cloudflare API: the name, the company account, the four
 * records, the nameservers, and going through Cloudflare. The panel's worker does each step; the page follows it.
 */
export function DomainSetup({ clientId }: { clientId: string }) {
  const tx = useBoardText();
  const me = useMe();
  const manage = hasPermission(me, MANAGE, "all");
  const reads = manage || hasPermission(me, "clients.view", "all");
  const seesServers = serverReaders.some((key) => hasPermission(me, key));
  const servers = useGetServersQuery({ search: "", status: "", provider: "", assigned: "", client: clientId, archived: "", page: 1 }, { skip: !seesServers });
  const mine = (servers.currentData?.results ?? []).filter((server) => !server.archived_at);
  const inUse = mine.filter((server) => ["provisioned", "ready", "maintenance"].includes(server.status));
  // the backend's rule (cloudflare/gate.py): the records come before Prepare, on a planned server whose address and
  // fingerprint are confirmed, and never move to it from a server in use
  const usable = inUse.length ? inUse : mine.filter((server) => server.status === "planned" && server.address && server.ssh_host_key_fingerprint);
  const [chosen, setChosen] = useState("");
  const server = usable.find((one) => one.id === chosen) ?? usable[0];
  const [poll, setPoll] = useState(0);
  const query = useGetDomainQuery({ clientId, server: server?.id }, { skip: !reads || (seesServers && servers.isLoading), pollingInterval: poll, skipPollingIfUnfocused: true, refetchOnMountOrArgChange: true });
  const state = query.data; // kept while the server is being chosen;
  const working = state?.step_state === "queued" || state?.step_state === "running";
  const every = working ? 3_000 : state?.zone.added && state.zone.status !== "active" ? 60_000 : 0;
  useEffect(() => setPoll(every), [every]);
  useFollow(state ? `${state.domain}:${state.zone.status}:${state.step}:${state.step_state}` : null);
  const [step, stepping] = useDomainStepMutation();
  const [send, error] = useSend();

  if (!reads) return null; // the line above says who may see it
  if (query.isError && !state) return <Problem error={query.error} />;
  if (!state) return <Skeleton aria-hidden className="h-32 rounded-xl" />;
  if (!state.domain) return hasPermission(me, "clients.manage") ? <NameForm clientId={clientId} /> : <p className="m-0 text-[13px] text-t3">{tx("Someone who may edit clients records the domain first.")}</p>;
  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-[13px] text-t2">{tx("Client domain")} <Mono className="whitespace-normal break-all text-[13px] font-medium text-t1">{state.domain}</Mono></p>
      {!state.enabled && <><Note tone="warn" title={tx("Cloudflare is not connected yet")}>{tx("A technical person connects the company account on the panel's own server. Until then the records are made by hand.")}</Note><ByHand domain={state.domain} server={server} /></>}
      {usable.length > 1 && <div className="flex max-w-[360px] flex-col gap-1.5"><span className="text-[12.5px] font-medium text-t2">{tx("Server the names point at")}</span><SelectField aria-label={tx("Server the names point at")} value={server!.id} onValueChange={setChosen} options={usable.map((one) => ({ value: one.id, label: one.label }))} /></div>}
      {working && state.step && <p role="status" className="m-0 flex items-center gap-2 text-[13px] text-t2"><Loader2 aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />{tx(WAITS[state.step])}</p>}
      {!working && state.error && <Note tone={state.error.startsWith("needs_") ? "warn" : "bad"} role="alert" title={tx(domainWords(state.error))} />}
      {state.enabled && !state.zone.added && (
        <Part title={tx("Add to Cloudflare")}>
          <p className="m-0 text-[13px] leading-[1.6] text-t2">{tx("The panel adds the domain to the company account. Nothing changes for visitors until the nameservers are changed.")}</p>
          <Problem error={error} />
          {manage && <div><Button type="button" disabled={working || stepping.isLoading} onClick={() => void send(() => step({ clientId, action: "zone" }))}>{tx("Add to Cloudflare")}</Button></div>}
          <details className="text-[13px] text-t2"><summary className="cursor-pointer">{tx("The domain stays somewhere else")}</summary><div className="mt-2"><ByHand domain={state.domain} server={server} /></div></details>
        </Part>
      )}
      {state.enabled && state.zone.added && <OnCloudflare clientId={clientId} state={state} server={server} seesServers={seesServers} manage={manage} />}
      {!manage && <p className="m-0 text-[12.5px] text-t3">{tx("Changing the domain needs the permission to manage clients' domains.")}</p>}
    </div>
  );
}
