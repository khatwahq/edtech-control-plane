import { Check, CircleAlert, CircleCheck, Loader2, TriangleAlert } from "lucide-react";
import { type FormEvent, Fragment, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { useDispatch } from "react-redux";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import {
  firstDeployPath, PREPARE_POLL_MS, type PrepareRun, type PrepareView, WORKING, useCancelPrepareMutation, useConfirmHostKeyMutation, useGetPrepareQuery, useMakeServerKeysMutation,
  useRemovePrepareKeyMutation, useRequestPrepareMutation, useRunPrepareMutation,
} from "@/features/fleet/prepareApi";
import { PREPARE_FAILURE_TEXT, prepareFailureText } from "@/features/fleet/prepareCodes";
import { useT } from "@/i18n";
import { api } from "@/lib/api/api";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExactIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { refusalWords } from "./wizardSteps";

const NOTE = { ok: ["bg-ok-tint", "text-ok-text", CircleCheck], warn: ["bg-warn-tint", "text-warn-text", TriangleAlert], bad: ["bg-bad-tint", "text-bad", CircleAlert] } as const;

function Note({ tone, title, children, role }: { tone: keyof typeof NOTE; title: string; children?: ReactNode; role?: "alert" | "status" }) {
  const [box, mark, Icon] = NOTE[tone];
  return (
    <div role={role} className={cn("flex items-start gap-2.5 rounded-lg px-3.5 py-3 text-[13px] leading-[1.6] text-t1", box)}>
      <Icon aria-hidden="true" strokeWidth={1.75} className={cn("mt-[3px] size-4 flex-none", mark)} />
      <div className="min-w-0"><p className="m-0 font-medium">{title}</p>{children && <div className="text-t2">{children}</div>}</div>
    </div>
  );
}

/** A public value in full; one click selects all of it (the panel makes no clipboard call). */
const Whole = ({ children }: { children: string }) => <Mono className="block select-all whitespace-normal break-all rounded-lg bg-soft px-3 py-2.5 text-[12.5px] text-t1">{children}</Mono>;

function Problem({ error, words = {} }: { error: unknown; words?: Record<string, string> }) {
  const tx = useBoardText();
  const { language } = useT();
  if (!error) return null;
  const { code } = error as Partial<ApiError>;
  const known = (code && Object.hasOwn(words, code) ? words[code] : null) ?? refusalWords(code) ?? (code && Object.hasOwn(PREPARE_FAILURE_TEXT, code) ? prepareFailureText(code) : undefined);
  return <p role="alert" className="m-0 text-[13px] text-bad">{known ? tx(known) : language === "ar" ? tx("That did not work. Try again.") : describeApiError(error)}</p>;
}

/** The server's name typed by hand: the last check before something runs on it. */
function Typed({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const tx = useBoardText();
  const id = useId();
  return (
    <div className="flex max-w-[360px] flex-col gap-1.5">
      <label htmlFor={id} className="text-[12.5px] font-medium text-t2">{tx("Type the server's name to confirm")} <Mono className="text-[12px] text-t3">{label}</Mono></label>
      <Input id={id} dir="ltr" autoComplete="off" spellCheck={false} value={value} onChange={(event) => onChange(event.target.value)} />
    </div>
  );
}

/** One request at a time, with its refusal shown under the form. */
function useSend(): [(send: () => Promise<{ error?: unknown }>) => Promise<void>, unknown] {
  const [error, setError] = useState<unknown>(null);
  return [async (send) => { setError(null); const result = await send(); if (result.error) setError(result.error); }, error];
}

const KEY_CODES = ["no_provisioning_key", "provisioning_key_expired", "no_edtech_ops_key"];
/** Why making the keys ended, where Prepare's own sentence for the code would speak of a prepare. */
const KEYS_FAILED: Record<string, string> = { timeout: "The panel did not make the keys in time. Try again.", worker_error: "The keys were not made. Try again." };

/** The server's two SSH keys: a button makes them (only a backend without it shows the host commands), then the public line to add. */
function Keys({ view, alone }: { view: PrepareView; alone?: boolean }) {
  const tx = useBoardText();
  const { language } = useT();
  const { provisioning_key: key, keys_request: asked } = view;
  const [make, making] = useMakeServerKeysMutation();
  const [send, error] = useSend();
  const [here, setHere] = useState(false);
  const [replacing, setReplacing] = useState(false); // asked, before the code: a working line is about to stop
  const works = key && !view.blockers.includes("provisioning_key_expired");
  const waiting = asked?.state === "requested";
  const press = (replace: boolean) => { setHere(true); setReplacing(false); void send(() => make({ serverId: view.server.id, replace })); };
  const failed = asked?.state === "failed" && (here || !works || !view.edtech_ops_key) ? asked.failure_code : null;
  const shown = works && !waiting && (
    <div className="flex flex-col items-start gap-1.5">
      <p className="m-0 text-[13px] text-t2">{tx(alone ? "First add this one line to /root/.ssh/authorized_keys on the new server, from the provider's console. It is the public half only, and the panel removes it when it is done." : "First add this one line to root's authorized keys on the new server, from Contabo's console. It is the public half only, and the panel removes it when it is done.")}</p>
      <Whole>{key.public_key}</Whole>
      {key.expires_at && <p className="m-0 text-[12px] text-t3">{tx("Works until")} {formatExactIn(key.expires_at, language)}</p>}
    </div>
  );
  if (asked === undefined) {
    return (
      <>
        {shown || <Note tone="warn" title={tx("The panel's setup key for this server was not made yet.")}>{tx("A technical person makes it on the panel's own server with this command:")}<Whole>{view.host_commands.provisioning_key}</Whole></Note>}
        {!view.edtech_ops_key && <Note tone="warn" title={tx("The panel's deploy key for this server was not made yet.")}>{tx("A technical person makes it on the panel's own server with this command:")}<Whole>{view.host_commands.edtech_ops_key}</Whole></Note>}
      </>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      {shown}
      {waiting ? <p role="status" className="m-0 flex items-center gap-2 text-[13px] text-t2"><Loader2 aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />{tx("Making the server's keys…")}</p>
        : works && view.edtech_ops_key ? (replacing ? (
          <Note tone="warn" title={tx("Replace the setup line?")}>
            <div className="flex flex-col items-start gap-2.5"><span>{tx("The line above stops working as soon as the new one is made. If it is already on the server, the panel cannot get in until you put the new line there in its place, from the provider's console. The panel's deploy key does not change.")}</span>
              <div className="flex flex-wrap gap-2"><Button type="button" disabled={making.isLoading} onClick={() => press(true)}>{tx("Replace it")}</Button><Button type="button" variant="ghost" autoFocus onClick={() => setReplacing(false)}>{tx("Keep this line")}</Button></div></div>
          </Note>
        ) : <div><Button type="button" variant="ghost" size="compact" disabled={making.isLoading} onClick={() => setReplacing(true)}>{tx("Make a new line")}</Button></div>)
          : (
            <Note tone="warn" title={tx(key && !works ? "The setup line has expired. Make a new one." : "This server's keys are not made yet.")}>
              <div className="flex flex-col items-start gap-2.5"><span>{tx("The panel makes them itself, and the private halves never leave it. You then get one line to add to the server.")}</span>
                <Button type="button" disabled={making.isLoading} onClick={() => press(false)}>{tx("Make the keys")}</Button></div>
            </Note>
          )}
      {failed && !waiting && !error && <Problem error={{ code: failed }} words={KEYS_FAILED} />}
      <Problem error={error} />
    </div>
  );
}

/** `alone`: in the Prepare dialog of a server, outside the wizard, where nothing before it said what the server must be. */
function Request({ view, alone }: { view: PrepareView; alone?: boolean }) {
  const tx = useBoardText();
  const { server } = view;
  const [release, setRelease] = useState(view.releases[0]?.id ?? "");
  const [typed, setTyped] = useState("");
  const [request, requesting] = useRequestPrepareMutation();
  const [send, error] = useSend();
  // the keys have their own place above; everything else the server would refuse, before anything is pressed
  const missing = view.blockers.filter((code) => !KEY_CODES.includes(code)).map((code) => refusalWords(code) ?? "Something this step needs is still missing.");
  const ready = !view.blockers.length && Boolean(release);
  const submit = (event: FormEvent) => { event.preventDefault(); if (ready && !requesting.isLoading && typed.trim() === server.label) void send(() => request({ serverId: server.id, release, confirm: typed.trim() })); };
  return (
    <form onSubmit={submit} aria-label={tx("Read the fingerprint")} className="flex flex-col gap-4">
      {alone && (
        <Note tone="warn" title={tx("Before you start: a fresh Ubuntu 24.04 server, with root key login on.")}>
          {tx("The panel installs Docker and the packages the setup needs, sets the time zone, and adds a 4 GB swap file if there is none. Keep root key login on until it has finished.")}
        </Note>
      )}
      <Keys view={view} alone={alone} />
      {missing.length > 0 && <ul aria-label={tx("Still needed")} className="m-0 list-disc ps-5 text-[13px] text-t2">{missing.map((line) => <li key={line}>{tx(line)}</li>)}</ul>}
      {view.releases.length > 1 && (
        <div className="flex max-w-[360px] flex-col gap-1.5"><span className="text-[12.5px] font-medium text-t2">{tx("Release that sets the server up")}</span>
          <SelectField aria-label={tx("Release that sets the server up")} value={release} onValueChange={setRelease} options={view.releases.map((item) => ({ value: item.id, label: item.tag }))} /></div>
      )}
      {alone && view.refused_releases.length > 0 && (
        <div className="flex flex-col gap-1 text-[12.5px] leading-[1.6] text-t2">
          <span className="font-medium">{tx("Releases not offered")}</span>
          <ul aria-label={tx("Releases not offered")} className="m-0 list-disc ps-5">{view.refused_releases.map((item) => <li key={item.tag}><bdi>{item.tag}</bdi>: {tx(prepareFailureText(item.code))}</li>)}</ul>
        </div>
      )}
      <Typed label={server.label} value={typed} onChange={setTyped} />
      <Problem error={error} />
      <div><Button type="submit" disabled={!ready || typed.trim() !== server.label || requesting.isLoading}>{tx("Read the fingerprint")}</Button></div>
    </form>
  );
}

function Stop({ view, run }: { view: PrepareView; run: PrepareRun }) {
  const tx = useBoardText();
  const [cancel, cancelling] = useCancelPrepareMutation();
  const [send, error] = useSend();
  return <><Button type="button" variant="ghost" disabled={cancelling.isLoading} onClick={() => void send(() => cancel({ serverId: view.server.id, prepareId: run.id }))}>{tx("Stop this")}</Button><Problem error={error} /></>;
}

function Fingerprint({ view, run, alone }: { view: PrepareView; run: PrepareRun; alone?: boolean }) {
  const tx = useBoardText();
  const id = useId();
  const [compared, setCompared] = useState(false);
  const [confirm, confirming] = useConfirmHostKeyMutation();
  const [send, error] = useSend();
  const submit = (event: FormEvent) => { event.preventDefault(); if (compared && !confirming.isLoading) void send(() => confirm({ serverId: view.server.id, prepareId: run.id, fingerprint: run.presented_fingerprint })); };
  return (
    <form onSubmit={submit} aria-label={tx("Confirm the fingerprint")} className="flex flex-col gap-4">
      {/* in the wizard, the card above already names the server */}
      {alone && <p className="m-0 flex flex-wrap items-baseline gap-x-3 text-[13px]"><Mono className="text-[13px] text-t1">{view.server.label}</Mono><Mono className="select-all text-[12.5px] text-t3">{view.server.address}</Mono></p>}
      <div className="flex flex-col gap-1.5"><p className="m-0 text-[13px] text-t2">{tx(alone ? "The server showed this fingerprint. Compare it, letter by letter, with what the provider's console prints for this command:" : "The server showed this fingerprint. Compare it, letter by letter, with what Contabo's console prints for this command:")}</p>
        <Mono className="block select-all whitespace-normal break-all text-[12px] text-t3">ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub</Mono><Whole>{run.presented_fingerprint}</Whole></div>
      <div className="flex items-start gap-2.5 text-[13px] text-t1"><Checkbox id={id} className="mt-0.5" checked={compared} onCheckedChange={(value) => setCompared(value === true)} /><label htmlFor={id}>{tx("I compared it with the server's own console and it is the same.")}</label></div>
      <p className="m-0 text-[12.5px] leading-[1.6] text-t3">{tx("Confirming asks for your code and tells every Owner.")}</p>
      <Problem error={error} />
      <div className="flex flex-wrap items-center gap-2"><Button type="submit" disabled={!compared || confirming.isLoading}>{tx("Confirm the fingerprint")}</Button><Stop view={view} run={run} /></div>
    </form>
  );
}

function Run({ view, run }: { view: PrepareView; run: PrepareRun }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const [typed, setTyped] = useState("");
  const [start, starting] = useRunPrepareMutation();
  const [send, error] = useSend();
  const held = view.server.host_hold_until;
  const label = view.server.label;
  const submit = (event: FormEvent) => { event.preventDefault(); if (!held && !starting.isLoading && typed.trim() === label) void send(() => start({ serverId: view.server.id, prepareId: run.id, confirm: typed.trim() })); };
  return (
    <form onSubmit={submit} aria-label={tx("Prepare the server")} className="flex flex-col gap-4">
      {/* the last look before something runs as root: which server, which release, where */}
      <dl className="m-0 flex flex-col gap-2 text-[13px]">
        {([["Confirmed fingerprint", run.confirmed_fingerprint], ["Release", run.release.tag], ["App folder", run.app_dir]] as const).map(([name, value]) => value && (
          <div key={name} className="flex flex-wrap gap-x-4 gap-y-0.5"><dt className="w-32 flex-none text-t3">{tx(name)}</dt><dd className="m-0 min-w-0"><Mono className="select-all whitespace-normal break-all text-[12.5px] text-t1">{value}</Mono></dd></div>
        ))}
      </dl>
      {held ? <Note tone="warn" title={fill("The one-hour wait is running. Prepare can start at {time}.", { time: formatExactIn(held, language) })}>{tx("Any Owner can take the fingerprint back until then.")}</Note>
        : <p className="m-0 text-[13px] text-t2">{fill("Release {tag} sets the server up. It can take several minutes.", { tag: run.release.tag })}</p>}
      <Typed label={label} value={typed} onChange={setTyped} />
      <Problem error={error} />
      <div className="flex flex-wrap items-center gap-2"><Button type="submit" disabled={Boolean(held) || typed.trim() !== label || starting.isLoading}>{tx("Start preparing")}</Button><Stop view={view} run={run} /></div>
    </form>
  );
}

/** What the panel does, in its order. */
const STAGES = [
  ["fetching", "The files", "Fetched from the signed release, each one checked."], ["baseline", "Base system", "Updates, Docker and the basics."],
  ["running", "Server user and folders", "The deploy user, its key and the platform's folders."],
  ["app", "The platform's files", "The app folder, with the release's files in it."], ["env", "The platform's settings", "The settings files. Their secrets are made on the server itself."],
  ["sites", "Web addresses and certificate", "The client's addresses open on this server, over https."], ["harden", "Locking the server", "The firewall goes on. Root and password logins go off."],
  ["closing", "The setup key goes", "The panel removes its own way in as root."],
] as const;
const LATER: readonly string[] = ["app", "env", "sites", "harden"];
const stageName = (state: string) => STAGES.find(([name]) => name === state)?.[1] ?? state;
/** Nothing broke: something outside is not ready yet, and the same prepare is run again. */
const LATER_AGAIN = ["sites_dns_not_ready", "sites_certificate_later"];

function Stages({ run }: { run: PrepareRun }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  // an older release has nothing for the later stages: its prepare goes from the setup straight to the end
  const short = run.steps_after_setup === undefined ? ["closing", "ok"].includes(run.state) && !run.stages.length : !run.steps_after_setup;
  const stages = STAGES.filter(([state]) => !short || !LATER.includes(state));
  const at = run.state === "ok" ? stages.length : stages.findIndex(([state]) => state === run.state);
  return (
    <div aria-live="polite" className="flex flex-col gap-2.5">
      <ol aria-label={tx("Stages")} className="m-0 flex list-none flex-col rounded-xl border border-line p-0">
        {stages.map(([state, name, text], index) => (
          <li key={state} aria-current={index === at ? "step" : undefined} className="flex min-h-14 items-center gap-3 border-t border-line px-4 py-2 first:border-t-0">
            {index < at ? <span aria-hidden="true" className="flex size-5 flex-none items-center justify-center rounded-full bg-success text-surface"><Check strokeWidth={2.6} className="size-3" /></span>
              : index === at ? <Loader2 aria-hidden="true" className="size-5 flex-none animate-spin text-primary-text motion-reduce:animate-none" /> : <span aria-hidden="true" className="size-5 flex-none rounded-full border-[1.5px] border-line-panel" />}
            <span className="flex min-w-0 flex-col"><span className={cn("text-[13.5px] font-medium", index <= at ? "text-t1" : "text-t3")}>{tx(name)}</span>{text && <span className="text-[12px] text-t3">{tx(text)}</span>}</span>
            <span className="sr-only">{tx(index < at ? "done" : index === at ? "running now" : "not started")}</span>
          </li>
        ))}
      </ol>
      {run.deadline && at < stages.length && <p className="m-0 text-[12px] text-t3">{fill("This stage stops by itself at {time} at the latest.", { time: formatExactIn(run.deadline, language) })}</p>}
    </div>
  );
}

/** What the two scripts reported, field by field: a field they did not send is left out. */
function resultRows({ baseline, result, release, app_dir, stages }: PrepareRun): Record<string, [string, string | number | null][]> {
  return {
    "Base system": baseline ? [["Result", baseline.status], ["Exit code", baseline.exit_code], ["Packages installed", baseline.installed], ["Docker", baseline.docker], ["Docker Compose", baseline.compose], ["Swap", baseline.swap],
      ["Time zone", baseline.timezone], ["SSH Include line", baseline.ssh_include], ["Changes made", baseline.changed]] : [],
    "Server user and folders": result.status ? [["Result", result.status], ["Exit code", result.exit_code], ["Release", release.tag], ["App folder", app_dir], ["Release floor", result.floor], ["Release signing key", result.release_key], ["Changes made", result.changed]] : [],
    ...Object.fromEntries(stages.map(({ name, summary }) => [stageName(name), summary ? [["Result", summary.status], ["Exit code", summary.exit_code], ["Certificate", summary.cert ?? null], ["Certificate ends", summary.cert_expiry ?? null], ["Firewall", summary.ufw ?? null], ["SSH settings", summary.sshd ?? null], ["People with a key", summary.owner_keys ?? null], ["Changes made", summary.changed]] : []])),
  };
}

/** The scripts' own words, for a technical person: closed until asked for. */
function Technical({ run, alone, open }: { run: PrepareRun; alone?: boolean; /** Start open: to be read before a second try. */ open?: boolean }) {
  const tx = useBoardText();
  const parts: [string, string][] = [["Base system", [run.baseline?.reason, run.baseline_log].filter(Boolean).join("\n")], ["Server user and folders", [run.result.reason, run.log].filter(Boolean).join("\n")],
    ...run.stages.map((stage): [string, string] => [stageName(stage.name), stage.log])];
  const rows = alone ? resultRows(run) : {};
  const shown = parts.filter(([name, text]) => text || rows[name]?.length);
  if (!shown.length) return null;
  return (
    <details open={open} className="rounded-xl border border-line px-4 py-3 text-[13px] text-t2"><summary className="cursor-pointer font-medium text-t1">{tx("Technical details")}</summary>
      {shown.map(([name, text]) => <div key={name} className="mt-3"><p className="m-0 mb-1 text-[12.5px] text-t3">{tx(name)}</p>
        {Boolean(rows[name]?.length) && (
          <dl aria-label={tx(name)} className="m-0 mb-2 grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-x-3 gap-y-1 text-[12.5px]">
            {rows[name]!.filter(([, value]) => value !== null && value !== "").map(([term, value]) => <Fragment key={term}><dt className="text-t3">{tx(term)}</dt><dd className="m-0"><Mono className="whitespace-normal break-all text-t1">{value}</Mono></dd></Fragment>)}
          </dl>
        )}
        {text && <pre dir="ltr" className="m-0 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-soft p-3 font-mono text-[12px] text-t1">{text}</pre>}</div>)}
    </details>
  );
}

function KeyLeft({ view, run }: { view: PrepareView; run: PrepareRun }) {
  const tx = useBoardText();
  const [typed, setTyped] = useState("");
  const [remove, removing] = useRemovePrepareKeyMutation();
  const [send, error] = useSend();
  const label = view.server.label;
  const submit = (event: FormEvent) => { event.preventDefault(); if (!removing.isLoading && typed.trim() === label) void send(() => remove({ serverId: view.server.id, prepareId: run.id, confirm: typed.trim() })); };
  return (
    <form onSubmit={submit} aria-label={tx("Remove the setup key")} className="flex flex-col gap-4">
      <Note tone="bad" role="alert" title={tx("The server is set up, but it still accepts the panel's setup key.")}>{tx("No deploy is offered until the key is gone. Remove it again, or delete its line on the server and then press the button.")}</Note>
      <Typed label={label} value={typed} onChange={setTyped} /><Problem error={error} />
      <div><Button type="submit" disabled={typed.trim() !== label || removing.isLoading}>{tx("Remove the setup key")}</Button></div>
    </form>
  );
}

/**
 * The wizard's two server steps for one server, on the Prepare API (Owners only): `confirm` reads the fingerprint and has
 * it confirmed, `prepare` runs the setup and follows it. Each state of the prepare has one place, so both steps can be
 * opened at any time; what a step cannot do yet it says. `whole` is the Prepare dialog of a server: the same states one
 * after the other in one place, with what the wizard says around it and the way to the first deploy.
 */
export function ServerSetup({ serverId, part, onOther }: { serverId: string; part: "confirm" | "prepare"; onOther: () => void } | { serverId: string; part: "whole"; onOther?: undefined }) {
  const alone = part === "whole";
  const [again, setAgain] = useState<string | null>(null);
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [poll, setPoll] = useState(0);
  const query = useGetPrepareQuery(serverId, { pollingInterval: poll, skipPollingIfUnfocused: true, refetchOnMountOrArgChange: true });
  const view = query.currentData;
  const run = view?.prepare ?? null;
  // while a worker is busy, and during the hour's wait, the page asks again by itself
  const every = (run && WORKING.includes(run.state)) || view?.keys_request?.state === "requested" ? PREPARE_POLL_MS : run?.state === "confirmed" ? 30_000 : 0;
  useEffect(() => setPoll(every), [every]);
  // the step's own line, its done mark and the server's state follow the prepare at once, not at the next look
  const dispatch = useDispatch();
  const seen = useRef<string | null>(null);
  const now = view ? `${run?.id ?? ""}:${run?.state ?? ""}` : null;
  useEffect(() => {
    if (seen.current !== null && now !== null && seen.current !== now) dispatch(api.util.invalidateTags(["Onboarding", "Servers"]));
    if (now !== null) seen.current = now;
  }, [now, dispatch]);
  if (query.isError && !view) return <Problem error={query.error} />;
  if (!view) return <Skeleton aria-hidden className="h-32 rounded-xl" />;
  const early = !run || ["requested", "host_key_shown", "failed"].includes(run.state);

  if (run?.state === "failed") {
    const calm = LATER_AGAIN.includes(run.failure_code);
    // root login may be off already: read first, a plain second try may not get in
    const read = run.failure_code === "harden_lost" || run.failure_code === "harden_lockout";
    return (
      <div className="flex flex-col gap-4">
        <Note tone={calm ? "warn" : "bad"} role="alert" title={tx(calm ? "Not ready yet: run it again later." : "Prepare did not finish.")}>{tx(prepareFailureText(run.failure_code))}</Note>
        {/* the server's own words on why a later stage stopped: some of the texts above send the person to them */}
        {run.stages.map((stage) => stage.summary?.reason && <Whole key={stage.name}>{stage.summary.reason}</Whole>)}
        <Technical run={run} alone={alone} open={read} />
        {!view.server.archived && (part === "prepare" || (alone && again !== run.id) ? <div><Button type="button" variant={read ? "secondary" : "default"} onClick={onOther ?? (() => setAgain(run.id))}>{tx("Start again")}</Button></div> : <Request key={run.id} view={view} alone={alone} />)}
      </div>
    );
  }
  if (part === "prepare" && early) return <div className="flex flex-col items-start gap-3"><p className="m-0 text-[13px] text-t2">{tx("The fingerprint comes first.")}</p><Button type="button" variant="secondary" onClick={onOther}>{tx("Confirm the server")}</Button></div>;
  if (!run) return <Request view={view} alone={alone} />;
  if (run.state === "requested") return <p role="status" className="m-0 flex items-center gap-2 text-[13px] text-t2"><Loader2 aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />{tx("Reading the server's fingerprint, without logging in…")}</p>;
  if (run.state === "host_key_shown") return <Fingerprint view={view} run={run} alone={alone} />;
  if (part === "confirm") return <div className="flex flex-col items-start gap-3"><p className="m-0 text-[13px] text-t2">{tx("Confirmed fingerprint")}</p><Whole>{run.confirmed_fingerprint || view.server.ssh_host_key_fingerprint}</Whole><Button type="button" variant="secondary" onClick={onOther}>{tx("Go to Prepare")}</Button></div>;
  if (run.state === "confirmed") return <Run view={view} run={run} />;
  if (run.state === "key_left") return <><KeyLeft view={view} run={run} /><Technical run={run} alone={alone} /></>;
  return (
    <div className="flex flex-col gap-4">
      {run.state === "ok" && <Note tone="ok" title={tx("The server is prepared.")}>{tx(run.root_line_removed ? "It no longer accepts the panel's setup key, and the key is destroyed." : "The setup key expired and is destroyed. The server did not confirm that its line is gone, so check it by hand.")}</Note>}
      <Stages run={run} />
      {alone && run.state === "ok" && view.server.client && (
        <p className="m-0 text-[13px] leading-[1.6] text-t2">{tx("Next: the first deploy, with the client's features file.")} <Link to={firstDeployPath(view.server.client.id)} className="font-medium text-primary-text hover:underline">{fill("Open the deployments of {name}", { name: view.server.client.name })}</Link></p>
      )}
      <Technical run={run} alone={alone} />
    </div>
  );
}
