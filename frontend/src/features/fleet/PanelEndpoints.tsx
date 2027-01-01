import { Loader2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger } from "@/components/ui/dialog";
import { Field, FormError } from "@/components/ui/field";
import { SheetBody, SheetFooter, SheetForm, SheetFrame } from "@/components/ui/form-sheet";
import { Input } from "@/components/ui/input";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect } from "@/components/ui/select-field";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatExactIn } from "@/lib/datetime";
import { type FilledText, useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ENDPOINTS_FAILURE_TEXT, endpointsFailureText } from "./endpointsCodes";
import {
  ENDPOINTS_POLL_MS, ENDPOINTS_WORKING, type EndpointsScope, type EndpointsSetAnswer, type EndpointsView,
  useGetEndpointsQuery, useSetEndpointsMutation, useShowEndpointsMutation,
} from "./endpointsApi";
import { Code, Fact, Facts, PartNote } from "./sheetParts";

const SMALL = "m-0 text-[12px] text-t3";

function Value({ value, missing = "—" }: { value: string | null | undefined; missing?: string }) {
  return value ? <Code>{value}</Code> : <span className="text-t3">{missing}</span>;
}

function Compare({ view }: { view: EndpointsView }) {
  const tx = useBoardText();
  const { current, panel, mismatch } = view;
  const rows: [string, "registry_host" | "hooks_base_url", string | null | undefined, string][] = [
    ["Registry host", "registry_host", current?.registry_host, panel.registry_host],
    ["Hooks address", "hooks_base_url", current?.hooks_base_url, panel.hooks_base_url],
  ];
  return (
    <Facts>
      {rows.map(([term, key, server, own]) => (
        <Fact key={term} label={tx(term)}>
          <span className="flex flex-col gap-1">
            <span>
              <span className="text-t3">{tx("This server:")} </span>
              {current ? <Value value={server} missing={tx("never set")} /> : <span className="text-t3">{tx("not read yet")}</span>}
              {mismatch.includes(key) && <StatusBadge tone="warn" className="ms-2">{tx("differs")}</StatusBadge>}
            </span>
            <span><span className="text-t3">{tx("This panel:")} </span><Value value={own} missing={tx("not set")} /></span>
          </span>
        </Fact>
      ))}
    </Facts>
  );
}

const SCOPE_LABEL: Record<EndpointsScope, string> = {
  server: "This server only",
  client: "Every server of this client",
  all: "Every server of every client",
};

/**
 * The server's refusal in the panel's language. One that names a release or an image has no sentence of its own in
 * Arabic: its code's usual one stands for it. `owner_required` is shared with maintenance: here it says what it means here.
 */
function refusalIn(fill: FilledText, arabic: boolean, code: string | undefined, message: string): string {
  if (code === "owner_required") return fill("Only an Owner may see or change a server's panel endpoints.");
  if (code === "no_server_to_update") {
    // the server's sentence, then why its first server was refused; a check without its own words sends its code ("host hold")
    const why = message.replace("No server can be updated. ", "");
    const reason = /^Refused by the pre-checks: (.+)\.$/.exec(why)?.[1]?.replaceAll(" ", "_") ?? "";
    const text = Object.hasOwn(ENDPOINTS_FAILURE_TEXT, reason) ? ENDPOINTS_FAILURE_TEXT[reason]! : why;
    const said = fill(text);
    return arabic && said === text ? fill("No server can be updated.") : `${fill("No server can be updated.")} ${said}`;
  }
  const said = fill(message);
  return arabic && said === message && code && Object.hasOwn(ENDPOINTS_FAILURE_TEXT, code) ? fill(ENDPOINTS_FAILURE_TEXT[code]!) : said;
}

function useRefusal() {
  const fill = useFilledBoardText();
  const { language } = useT();
  return (error: unknown) => (error ? refusalIn(fill, language === "ar", (error as { code?: string }).code, describeApiError(error)) : null);
}

const WHAT = "Points the server at this panel: its registry host and its reporting agent's addresses. The values are always this panel's own; nothing here can be typed in.";

function UpdateDialog({ view, working }: { view: EndpointsView; working: boolean }) {
  const fill = useFilledBoardText();
  const refusal = useRefusal();
  const [open, setOpen] = useState(false);
  const [scope, setScope] = useState<EndpointsScope>("server");
  const [typed, setTyped] = useState("");
  const [answer, setAnswer] = useState<EndpointsSetAnswer | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [send, sending] = useSetEndpointsMutation();
  const expected = view.confirm[scope];
  const scopes: EndpointsScope[] = view.client ? ["server", "client", "all"] : ["server", "all"];
  const blocked = Boolean(view.panel.problem);

  function reset(next: boolean) {
    setOpen(next);
    if (!next) {
      setAnswer(null);
      setError(null);
      setTyped("");
      setScope("server");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (blocked || sending.isLoading || typed.trim() !== expected) return;
    setError(null);
    const result = await send({ serverId: view.server.id, scope, confirm: typed.trim() });
    if (result.error) setError(result.error);
    else setAnswer(result.data);
  }

  const title = fill("Update panel endpoints");
  return (
    <Dialog open={open} onOpenChange={reset}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" disabled={blocked || working}>{title}</Button>
      </DialogTrigger>
      {open && (
        <SheetFrame title={title} description={fill(WHAT)}>
          {answer ? (
            <>
              <SheetBody>
                <PartNote tone="ok" title={answer.queued.length === 1 ? fill("1 server is being updated.") : fill("{count} servers are being updated.", { count: answer.queued.length })}>
                  <p className="m-0">{fill("Each one is its own job in the audit log. Its sheet shows the result when it ends.")}</p>
                  <ul className="m-0 list-disc ps-5" aria-label={fill("Being updated")}>
                    {answer.queued.map((item) => <li key={item.job}><Code>{item.server.label}</Code></li>)}
                  </ul>
                </PartNote>
                {answer.skipped.length > 0 && (
                  <PartNote tone="warn" title={fill("Skipped")}>
                    <ul className="m-0 flex list-disc flex-col gap-1 ps-5" aria-label={fill("Skipped")}>
                      {answer.skipped.map((item) => <li key={item.server.id}><Code>{item.server.label}</Code>: {refusal(item)}</li>)}
                    </ul>
                  </PartNote>
                )}
              </SheetBody>
              <SheetFooter><div className="flex justify-end"><Button type="button" size="large" onClick={() => reset(false)}>{fill("Close")}</Button></div></SheetFooter>
            </>
          ) : (
            <SheetForm onSubmit={submit} busy={sending.isLoading} disabled={blocked || typed.trim() !== expected} submit={title}
              note={fill("You will be asked for a fresh authenticator code.")} error={refusal(error)}>
              <p className="m-0 text-[13px] leading-[1.65] text-t2">{fill(WHAT)}</p>
              <Facts>
                <Fact label={fill("Registry host")}><Value value={view.panel.registry_host} /></Fact>
                <Fact label={fill("Hooks address")}><Value value={view.panel.hooks_base_url} /></Fact>
              </Facts>
              <ul className="m-0 flex list-disc flex-col gap-1 ps-5 text-[12.5px] leading-[1.65] text-t2">
                <li>{fill("The server re-tags the images it has under the new registry host. Nothing is pulled and the app keeps running.")}</li>
                <li>{fill("Its next deployment pulls from this panel's registry. Only the reporting agent restarts now.")}</li>
                <li>{fill("One server at a time: a server with a deployment or another job under way is skipped.")}</li>
              </ul>
              <LabeledSelect label={fill("Which servers")} value={scope} onValueChange={(next) => { setScope(next as EndpointsScope); setTyped(""); }}
                options={scopes.map((item) => ({ value: item, label: fill(SCOPE_LABEL[item]) }))} />
              <Field label={fill("Type {name} to confirm", { name: expected })}>
                <Input dir="ltr" autoComplete="off" spellCheck={false} value={typed} onChange={(event) => setTyped(event.target.value)} />
              </Field>
            </SheetForm>
          )}
        </SheetFrame>
      )}
    </Dialog>
  );
}

function Latest({ view }: { view: EndpointsView }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const job = view.latest;
  if (!job) return null;
  if (ENDPOINTS_WORKING.includes(job.state)) {
    return (
      <p role="status" className="m-0 flex items-center gap-2 text-[13px] text-t2">
        <Loader2 aria-hidden="true" className="size-4 flex-none animate-spin motion-reduce:animate-none" />
        {fill(job.action === "set" ? "Updating the server's panel endpoints…" : "Reading the server's panel endpoints…")}
      </p>
    );
  }
  const when = job.finished_at && <p className={SMALL}>{formatExactIn(job.finished_at, language)}</p>;
  if (job.state === "failed") {
    return (
      <PartNote tone="bad" title={fill(job.action === "set" ? "The update failed." : "Reading the server failed.")}>
        <p className="m-0">{failureIn(fill, job.failure_code, view.upgrade_from)}</p>{when}
      </PartNote>
    );
  }
  if (job.action !== "set") return null;
  const unchanged = job.result?.status === "unchanged";
  return (
    <PartNote tone="ok" title={fill(unchanged ? "The server already pointed at this panel." : "The server now points at this panel.")}>
      {!unchanged && job.result && (
        <p className="m-0">{fill("{count} image tags moved to the new registry host. Reporting agent: {agent}.", { count: job.result.retagged ?? 0, agent: fill(AGENT_TEXT[job.result.agent] ?? job.result.agent) })}</p>
      )}
      {when}
    </PartNote>
  );
}

/** Why a job failed, in the panel's language; the one that names a release has it filled in. */
const failureIn = (fill: FilledText, code: string, release: string) =>
  code === "scripts_too_old" ? fill("This server's ops scripts are too old for this. Re-run the setup from release {release} first.", { release }) : fill(endpointsFailureText(code, release));

const AGENT_TEXT: Record<string, string> = {
  restarted: "restarted",
  not_enabled: "not enabled on this server",
  restart_failed: "did not restart",
  not_run: "not needed",
};

/**
 * "Panel endpoints" on the Server sheet (GAP 15), Owners only (the API refuses anyone else; the section is only shown
 * to them): what the server holds against this panel's own values, a warning when they differ, "Check now" (read only)
 * and "Update panel endpoints" (step-up, typed confirmation; one server, its client's servers or all servers).
 */
export function PanelEndpoints({ serverId }: { serverId: string }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const refusal = useRefusal();
  const [poll, setPoll] = useState(0);
  const query = useGetEndpointsQuery(serverId, { pollingInterval: poll, skipPollingIfUnfocused: true });
  const [look, looking] = useShowEndpointsMutation();
  const [error, setError] = useState<unknown>(null);
  const view = query.currentData;
  const working = Boolean(view?.latest && ENDPOINTS_WORKING.includes(view.latest.state));
  useEffect(() => setPoll(working ? ENDPOINTS_POLL_MS : 0), [working]);

  if (query.error) return <QueryError title={fill("Could not load the panel endpoints")} error={query.error} retry={query.refetch} />;
  if (!view) return <Spinner />;

  async function check() {
    setError(null);
    const result = await look({ serverId });
    if (result.error) setError(result.error);
  }

  const neverSet = view.current !== null && view.current.hooks_base_url === null;
  return (
    <div className="flex flex-col gap-3">
      {view.panel.problem && <PartNote tone="warn"><p className="m-0">{failureIn(fill, view.panel.problem, view.upgrade_from)}</p></PartNote>}
      {view.mismatch.length > 0 && (
        <PartNote tone="warn" title={fill("This server does not point at this panel.")}>
          <p className="m-0">
            {fill(neverSet ? "Its reporting agent's address was never set." : "It still holds another panel's values.")}{" "}
            {fill("Its next deployment or report would go elsewhere. Update its panel endpoints.")}
          </p>
        </PartNote>
      )}
      <Compare view={view} />
      {view.current && <p className={SMALL}>{fill("Read from the server {time}.", { time: formatExactIn(view.current.seen_at, language) })}</p>}
      <Latest view={view} />
      <FormError message={refusal(error)} />
      <div className="flex flex-wrap gap-2">
        <Button type="button" size="sm" variant="secondary" disabled={working || looking.isLoading} onClick={check}>{fill("Check now")}</Button>
        <UpdateDialog view={view} working={working} />
      </div>
    </div>
  );
}
