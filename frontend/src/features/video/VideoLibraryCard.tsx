import { type ReactNode, useEffect, useState } from "react";

import { useAppDispatch } from "@/app/hooks";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import type { ClientDetail } from "@/features/fleet/fleetApi";
import { Card, TextLink } from "@/features/fleet/hub/parts";
import { SelectableValue } from "@/features/fleet/SelectableValue";
import { useT } from "@/i18n";
import { api } from "@/lib/api/api";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatClock, formatInstantDayShortIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { type FilledText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ACTION_TEXT, CONTROL_TEXT, NO_BUTTON_TEXT, OPTION_TEXT, PROTECTION_NEXT, PROTECTION_TEXT, REFUSAL_TEXT, SETTING_TEXT, STATE_TEXT, differingOptions, domainProblem, outcomeOf, protectionOf } from "./libraryCodes";
import {
  type LibraryAction, type LibraryJob, type LibrarySetting, VIDEO_MANAGE, VIDEO_VIEW, useGetVideoLibraryQuery, useLinkLibraryMutation, useRequestLibraryJobMutation,
} from "./videoApi";

const POLL_MS = 5_000;
/** The platform release that brings the server script, and the setup that puts it on a server. */
const SCRIPT_FROM = { version: "v1.4.2", setup: "edtech-ops-setup.sh" };
const JOB_TONE: Record<LibraryJob["state"], BadgeTone> = { queued: "neutral", running: "blue", done: "ok", failed: "bad", unknown: "warn" };
const SETTING_TONE: Record<LibrarySetting["state"], BadgeTone> = { same: "ok", differs: "warn", not_reported: "neutral" };
const SETTING_STATE: Record<LibrarySetting["state"], string> = { same: "As it should be", differs: "Different", not_reported: "Not reported · state" };

/**
 * The client's library at VStream, step by step: made by the panel, then the two secrets a person takes from VStream to
 * the client's own server, then connected. The panel never asks for those secrets, so there is no field here. Not drawn
 * without video.view, nor while the API answers 404 (the switch is off).
 */
export function VideoLibraryCard({ client }: { client: ClientDetail }) {
  return hasPermission(useMe(), VIDEO_VIEW) ? <Library key={client.id} client={client} /> : null;
}

function Library({ client }: { client: ClientDetail }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const archived = client.status === "archived";
  const manages = hasPermission(me, VIDEO_MANAGE) && !archived;
  const opensFeatures = hasPermission(me, "features.manage") || hasPermission(me, "features.sign"); // the Features tab's own
  const [poll, setPoll] = useState(0);
  const library = useGetVideoLibraryQuery(client.id, { pollingInterval: poll, skipPollingIfUnfocused: true, refetchOnMountOrArgChange: true }); // an old failed read is not shown again
  const [request, requesting] = useRequestLibraryJobMutation();
  const [link, linking] = useLinkLibraryMutation();
  const [refused, setRefused] = useState<unknown>(null);
  /** What was on the page when a request was accepted: no second one until a read shows something newer. */
  const [accepted, setAccepted] = useState<string | null>(null);
  const data = library.currentData;
  // a create that ended without a link says nothing any more once a person linked the library by hand
  const newest = data?.job ?? null;
  const settled = newest?.action === "create" && data?.library_id && !["", "created_not_set_up"].includes(newest.failure_code);
  const job = settled ? null : newest;
  const working = job?.state === "queued" || job?.state === "running";
  // a read that failed is not repeated by itself: the card says so, with Try again
  const follows = working && !library.isError;
  useEffect(() => setPoll(follows ? POLL_MS : 0), [follows]);

  // archived while the request waited: the client on the page is old, and so are its buttons
  const dispatch = useAppDispatch();
  const archivedSince = newest?.failure_code === "client_archived" && client.status !== "archived" ? newest.id : null;
  useEffect(() => {
    if (archivedSince) dispatch(api.util.invalidateTags(["Clients"]));
  }, [archivedSince, dispatch]);

  const title = fill("Video library (VStream)");
  if ((library.error as { status?: number } | undefined)?.status === 404) return null;
  if (library.isError || !data) return library.isError ? <Card title={title}><QueryError compact title={fill("Could not load")} error={library.error} retry={library.refetch} /></Card> : null;

  const problem = domainProblem(client.domain);
  const linked = data.library_id !== null;
  const shown = `${newest?.id ?? ""} ${data.library_version}`; // a new job has a new id, a new link a new version
  const busy = working || accepted === shown || requesting.isLoading || linking.isLoading;
  const when = (value: string) => `${formatInstantDayShortIn(value, language)} · ${formatClock(value)}`;
  const version = data.library_version;
  const settle = (result: { error?: unknown }) => {
    setRefused(result.error ?? null);
    if (!result.error) setAccepted(shown);
  };
  const ask = async (action: LibraryAction) => settle(await request({ clientId: client.id, action, version }));
  const button = (action: LibraryAction, label: string, variant: "default" | "secondary" = "secondary") => manages && !problem && (
    <Button type="button" size="compact" variant={variant} disabled={busy} onClick={() => void ask(action)}>{fill(label)}</Button>
  );
  const found = job?.failure_code === "library_exists" && !linked ? job : null;
  const code = (refused as { code?: string } | null)?.code;
  const outcome = job ? outcomeOf(job) : { said: [], next: [] };
  const protection = protectionOf(newest, data.library_id);
  // what to press is said only where the button is; anyone else reads who can go on
  const has = manages && !problem && (job?.action === "create" && job.failure_code !== "created_not_set_up" ? !linked : linked);
  const noButton = (outcome.next.length > 0 || found) && !manages ? NO_BUTTON_TEXT[archived ? "archived" : "permission"] : null;
  const connect = data.connected_at ? "Connect again" : "Connect · state"; // the button's name, in the sentences too

  return (
    <Card title={title}>
      {problem && <p className="m-0 text-[12.5px] leading-[1.7] text-warn-text">{fill(REFUSAL_TEXT[problem]!)}</p>}
      <ol className="m-0 flex list-none flex-col p-0">
        <Step n={1} title={fill("Create the library")} badge={linked && <StatusBadge tone="ok" dot>{fill("Linked · state")}</StatusBadge>} action={!linked && button("create", "Create library", "default")}>
          {fill(!linked ? "The panel makes it at VStream with this client's name, protected and open only to the client's own sites." : PROTECTION_TEXT[protection])}
          {linked && protection === "unchecked" && manages && !problem && ` ${fill(PROTECTION_NEXT)}`}
        </Step>
        <Step n={2} title={fill("Get the two secrets from VStream")}>
          {fill("In VStream's dashboard, open this library, make its API key and show its webhook secret. Keep them there until the next step: never write them in the panel, a chat or an email.")}
        </Step>
        <Step n={3} title={fill("Run this on the client's server")}>
          <ul className="m-0 list-disc ps-4">
            <li><WithCode text={fill("It asks for two hidden values: the library's API key, then the webhook secret. It needs a terminal: over ssh, use {command}.")} code={{ command: "ssh -t" }} /></li>
            <li>{fill("When it says ready, the values are set on the server. That does not mean that VStream accepted them.")}</li>
            <li>{fill("The site's API restarts, for about a minute: choose a quiet moment.")}</li>
            <li><WithCode text={fill("The script is on a server only after {version} is deployed there and that release's server setup ({setup}) ran once.")} code={SCRIPT_FROM} /></li>
          </ul>
          {data.server ? (
            <div className="mt-1.5">
              {/* one line, never cut inside a word: it scrolls. A click selects the whole of it (no clipboard call: decision 22) */}
              <pre dir="ltr" tabIndex={0} aria-label={fill("The line to run")} className="m-0 overflow-x-auto rounded-lg border border-line bg-soft px-3 py-2.5 text-start"><code className="select-all whitespace-pre font-mono text-[12.5px] text-t1">{data.server.command}</code></pre>
              <span className="mt-1 block text-[12px] text-t3">{fill("Click the line to select it, then copy it.")}</span>
            </div>
          ) : !linked && <span className="mt-1 block text-t3">{fill("The line appears here once the library is linked.")}</span>}
        </Step>
        <Step n={4} title={fill("Connect the library")} badge={data.connected_at && <StatusBadge tone="blue" dot>{fill("Test message asked for")}</StatusBadge>}
          action={linked && button("connect", connect, data.connected_at ? "secondary" : "default")}>
          {data.connected_at
            ? fill("Last asked for: {when}. This does not say that the message arrived: check it on the client's platform.", { when: when(data.connected_at) })
            : fill("After step 3: VStream then sends its messages to the client's server, and a test message is asked for.")}
        </Step>
        <Step n={5} title={fill("Switch on the feature")} action={opensFeatures && <TextLink to="?tab=features">{fill("Features")}</TextLink>}>
          {fill("In Features, switch on VStream video and send the file to the server.")}
        </Step>
      </ol>
      <FormError message={refused ? (code && REFUSAL_TEXT[code] ? fill(REFUSAL_TEXT[code]) : describeApiError(refused)) : null} />
      {(job || linked) && (
        <div className="flex flex-col gap-3 border-t border-line pt-3.5">
          <div className="flex flex-wrap items-center gap-2.5">
            {job && (
              <>
                <span className="text-[12.5px] font-medium text-t2">{fill(ACTION_TEXT[job.action])}</span>
                <StatusBadge tone={JOB_TONE[job.state]} dot>{fill(STATE_TEXT[job.state])}</StatusBadge>
                <span className="text-[12px] text-t3">{when(job.finished_at ?? job.created_at)}</span>
              </>
            )}
            {linked && <span className="ms-auto flex flex-wrap gap-2">{button("check", "Check settings")}{button("apply", "Apply settings")}</span>}
          </div>
          {working && <p role="status" className="m-0 text-[12.5px] leading-[1.7] text-t3">{fill("It can wait behind a deploy. This page follows it.")}</p>}
          {outcome.said.length > 0 && job && <p className={cn("m-0 text-[12.5px] leading-[1.7]", job.state === "unknown" ? "text-warn-text" : "text-bad")}>{[...outcome.said, ...(has ? outcome.next : [])].map((text) => fill(text, { button: fill(connect) })).join(" ")}</p>}
          {found && (found.library_id ? (
            <div className="flex flex-col items-start gap-2 text-[12.5px] leading-[1.7] text-t2">
              <span>{fill("Its number is below.")}{manages && ` ${fill("Check in VStream that it is this client's, then link it.")}`}</span>
              <SelectableValue value={found.library_id} label="Library number" />
              {manages && (
                <Button type="button" size="compact" variant="secondary" disabled={busy}
                  onClick={() => void link({ clientId: client.id, libraryId: found.library_id!, version }).then(settle)}>{fill("Link this library")}</Button>
              )}
            </div>
          ) : <p className="m-0 text-[12.5px] leading-[1.7] text-t2">{fill("There is more than one with this name.")}{has && ` ${fill("Leave one of them with it in VStream, then press Create library again.")}`}</p>)}
          {noButton && <p className="m-0 text-[12.5px] leading-[1.7] text-t2">{fill(noButton)}</p>}
          {/* only of the library that is linked now: a create may have read another client's */}
          {job && linked && job.library_id === data.library_id && job.settings.length > 0 && <Settings rows={job.settings} before={job.settings_before} fill={fill} />}
        </div>
      )}
    </Card>
  );
}

/** A sentence whose {places} are typed by a person: each on one line and left to right by its element, so that a copy holds no invisible character. */
function WithCode({ text, code }: { text: string; code: Record<string, string> }) {
  return text.split(/(\{\w+\})/).map((part, index) => {
    const value = code[part.slice(1, -1)];
    return value ? <code key={index} dir="ltr" className="whitespace-nowrap font-mono text-[12px] text-t2">{value}</code> : part;
  });
}

function Step({ n, title, badge, action, children }: { n: number; title: string; badge?: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <li className={cn("flex gap-3 py-3", n > 1 && "border-t border-line")}>
      <span aria-hidden="true" className="flex size-[22px] flex-none items-center justify-center rounded-full bg-soft text-[12px] font-semibold text-t2">{n}</span>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex min-h-[22px] flex-wrap items-center gap-2.5">
          <h3 className="m-0 text-[13.5px] font-medium text-t1">{title}</h3>{badge}
          {action && <span className="ms-auto flex">{action}</span>}
        </div>
        <div className="text-[12.5px] leading-[1.7] text-t3">{children}</div>
      </div>
    </li>
  );
}

/** Each setting, what it should be and what VStream has. An object is told by the options of it that differ. */
function Settings({ rows, before, fill }: { rows: LibrarySetting[]; before: LibrarySetting[]; fill: FilledText }) {
  const { language } = useT();
  const label = (name: string) => fill(SETTING_TEXT[name] ?? name);
  const value = (of: unknown): ReactNode => typeof of === "boolean" ? fill(of ? "Yes · state" : "No · state")
    : of === null || of === undefined || of === "" ? "—"
      : Array.isArray(of) ? of.map((item, index) => <bdi key={index} dir="ltr" className="me-3 inline-block max-w-full [overflow-wrap:anywhere]">{String(item)}</bdi>)
        : <bdi className="[overflow-wrap:anywhere]">{String(of)}</bdi>;
  const word = (of: unknown): ReactNode => Array.isArray(of) ? of.map((item) => fill(CONTROL_TEXT[String(item)] ?? String(item))).join(language === "ar" ? "، " : ", ")
    : typeof of === "boolean" ? fill(of ? "On · state" : "Off · state") : value(of);
  const isObject = (of: unknown) => of !== null && typeof of === "object" && !Array.isArray(of);
  const fixed = before.filter((row) => row.state !== "same" && rows.find((now) => now.name === row.name)?.state === "same");
  const wrong = rows.filter((row) => row.state !== "same");
  return (
    <div className="flex flex-col gap-2 text-[12.5px]">
      {fixed.length > 0 && <p className="m-0 leading-[1.7] text-t2">{fill("Put right: {list}.", { list: fixed.map((row) => label(row.name)).join(language === "ar" ? "، " : ", ") })}</p>}
      <details open={wrong.length > 0} className="rounded-xl border border-line">
        <summary className="cursor-pointer px-3.5 py-2.5 text-t2">
          {wrong.length === 0 ? fill("Every setting is as it should be") : fill("Settings that need a look: {n} of {all}", { n: wrong.length, all: rows.length })}
        </summary>
        <ul className="m-0 list-none border-t border-line p-0">
          {rows.map((row) => (
            <li key={row.name} className="flex flex-col gap-1 border-t border-line px-3.5 py-2.5 first:border-t-0">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="text-t1">{label(row.name)}</span>
                <StatusBadge tone={SETTING_TONE[row.state]} dot className="ms-auto">{fill(SETTING_STATE[row.state])}</StatusBadge>
              </div>
              {row.state === "differs" && (isObject(row.wanted) ? (
                <ul className="m-0 flex list-none flex-col gap-1.5 p-0 text-t3">
                  {differingOptions(row.wanted, row.found).map((option) => (
                    <li key={option.name} className="flex flex-wrap gap-x-5 gap-y-0.5">
                      <span className="text-t2">{OPTION_TEXT[option.name] ? fill(OPTION_TEXT[option.name]!) : <bdi className="break-all">{option.name}</bdi>}</span>
                      <span>{fill("Should be:")} {word(option.wanted)}</span><span>{fill("In VStream:")} {word(option.found)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <span className="flex flex-wrap gap-x-5 gap-y-0.5 text-t3"><span>{fill("Should be:")} {value(row.wanted)}</span><span>{fill("In VStream:")} {value(row.found)}</span></span>
              ))}
              {row.state === "differs" && !row.applied && <span className="text-t3">{fill("The panel only shows this one. Change it in VStream.")}</span>}
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
