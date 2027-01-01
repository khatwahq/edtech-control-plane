import { Check, ChevronRight, Info, Plus } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { FormField } from "@/components/ui/form-field";
import { QueryError } from "@/components/ui/query-error";
import { SearchableSelect } from "@/components/ui/searchable-select";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { Switch } from "@/components/ui/switch";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { isOwner } from "@/features/fleet/hostRules";
import { ManageListLink } from "@/features/lists/ManageListLink";
import { CUSTOM, ChooseForm, ReapplyForm } from "@/features/packages/ClientPackage";
import { deliverable, deliveriesOf, hasNoServer } from "@/features/packages/deliveryRules";
import { DeliverDialog, FeaturesFileSection, HeldBanner, SignForm } from "@/features/packages/FeaturesFile";
import { MacRotationStatus } from "@/features/packages/MacRotation";
import { featureLabel, missingRequirements } from "@/features/packages/featureRules";
import {
  type CatalogFeature,
  type Package,
  useGetCatalogQuery,
  useGetClientPackageQuery,
  useGetPackagesQuery,
} from "@/features/packages/packagesApi";
import { deliveryText } from "@/features/packages/refusals";
import { choosableOf, runningOf } from "@/features/packages/runningModules";
import {
  type Deliveries,
  type FeatureFile,
  type SigningRequest,
  useGetDeliveriesQuery,
  useGetFeatureFilesQuery,
  useGetMacRotationsQuery,
  useGetSignableQuery,
  sentByItself,
  useGetSigningRequestsQuery,
} from "@/features/packages/signerApi";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "../fleetApi";
import { Card, Row } from "./parts";
import { PoweredByCard } from "./PoweredByCard";

const POLL_MS = 10_000;

/** Where the newest file stands: what the card "What you see after Apply" and the Status row say. */
type Phase = "none" | "waiting" | "held" | "ready" | "applying" | "live" | "failed" | "unknown";

/**
 * What comes next for a request the signer has not picked up yet. The panel does not know then whether a normal file
 * takes a module away, so it says both. The lengths are the shortest that production allows (backend settings/prod.py).
 */
const HELD_FIRST = "It is held for at least 60 minutes before it is signed. Any Owner can cancel it in that time.";
const WAITING: Record<SigningRequest["kind"], string> = {
  sign: "The signer picks this up in a moment. If it takes a module away, it is held for at least 60 minutes first.",
  mac_rotation: HELD_FIRST,
  rotation: HELD_FIRST,
  suspend: "It is held for at least 15 minutes before it is signed, unless another Owner approves it sooner. Any Owner can cancel it in that time.",
  unsuspend: "The signer will sign this in a moment.",
  renewal: "The signer will sign this in a moment.",
};

const sameSet = (a: string[], b: string[]) => a.length === b.length && a.every((key) => b.includes(key));

/** The newest file the person's Deliver would send: a key rotation's file never counts. */
function newestFile(files: FeatureFile[]): FeatureFile | undefined {
  return [...files].filter((file) => !file.rotation).sort((a, b) => b.version - a.version)[0];
}

function phaseOf(requests: SigningRequest[], file: FeatureFile | undefined, deliveries: Deliveries | undefined): { phase: Phase; reason: string } {
  if (requests.some((row) => row.state === "held")) return { phase: "held", reason: "" };
  if (requests.some((row) => row.state === "pending")) return { phase: "waiting", reason: "" };
  if (!file || !deliveries || deliveries.servers.length === 0) return { phase: "none", reason: "" };
  const newest = deliveries.servers.map((server) => deliveriesOf(deliveries, file.id, server.id)[0]);
  if (newest.some((row) => row && (row.state === "queued" || row.state === "running"))) return { phase: "applying", reason: "" };
  const bad = newest.find((row) => row && ["refused", "failed"].includes(row.state));
  if (bad) return { phase: "failed", reason: deliveryText(bad.result) };
  // the connection ended before the server answered: the file may be on it, so this is never called a failure
  if (newest.some((row) => row?.state === "unknown")) return { phase: "unknown", reason: "" };
  if (newest.every((row) => row?.state === "confirmed")) return { phase: "live", reason: "" };
  return { phase: "ready", reason: "" };
}

/** The Apply dialog: records the chosen set when it changed (features.manage), then asks the signer to sign it (features.sign). */
function ApplyDialog({ open, onOpenChange, clientId, needsChoose, dirty, draft, canManage, canSign, catalog }: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  clientId: string;
  needsChoose: boolean;
  dirty: boolean;
  draft: { choice: string; features: string[] } | null;
  canManage: boolean;
  canSign: boolean;
  catalog: CatalogFeature[] | undefined;
}) {
  const tx = useBoardText();
  const [stage, setStage] = useState<"choose" | "sign">(needsChoose && canManage ? "choose" : "sign");
  const chosen = useGetClientPackageQuery(clientId, { skip: !canManage }).currentData;
  const close = () => onOpenChange(false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[680px]">
        <DialogHeader><DialogTitle>{tx("Apply")}</DialogTitle></DialogHeader>
        <DialogDescription>{tx("Each change asks for a fresh code from your authenticator app and is recorded in the audit log.")}</DialogDescription>
        {stage === "choose" && chosen ? (
          dirty && draft
            ? <ChooseForm clientId={clientId} data={chosen} initial={draft} onDone={() => (canSign ? setStage("sign") : close())} />
            : <ReapplyForm clientId={clientId} data={chosen} onDone={() => (canSign ? setStage("sign") : close())} />
        ) : stage === "sign" && canSign ? (
          <SignForm clientId={clientId} catalog={catalog} onDone={close} />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

/**
 * The Features tab of the client hub (design board 31): the client's plan and its modules, the bar that says the choice
 * is not applied yet, what is live now, and what Apply does. Everything is the real thing: the plan is the chosen package
 * (features.manage), Apply is recording that choice and the signer's signing (features.sign), and the delivery states
 * come from the servers' own confirmations. The older tables (signing requests, signed files, key move) sit in
 * "Technical details" for an Owner.
 */
export function FeaturesTab({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const canManage = hasPermission(me, "features.manage");
  const canSign = hasPermission(me, "features.sign");
  const owner = isOwner(me);
  const archived = client.status === "archived";

  const chosenQuery = useGetClientPackageQuery(client.id, { skip: !canManage });
  const signable = useGetSignableQuery(client.id, { skip: canManage || !canSign });
  const data = chosenQuery.currentData ?? signable.currentData;
  const chosen = data?.chosen_package ?? null;
  const catalogQuery = useGetCatalogQuery(undefined, { skip: !canManage });
  const packagesQuery = useGetPackagesQuery("false", { skip: !canManage });
  const catalog = catalogQuery.currentData?.features;
  const packages = packagesQuery.currentData?.results;
  // what the plan and its modules are read from: one that failed must not look like "no package"
  const sources = canManage ? [chosenQuery, catalogQuery, packagesQuery] : canSign ? [signable] : [];
  const failed = sources.filter((query) => query.isError && !query.currentData);
  const waiting = sources.some((query) => !query.currentData);

  const [poll, setPoll] = useState(0);
  const requestsQuery = useGetSigningRequestsQuery(client.id, { pollingInterval: poll });
  const filesQuery = useGetFeatureFilesQuery(client.id, { pollingInterval: poll });
  const deliveriesQuery = useGetDeliveriesQuery(client.id, { pollingInterval: poll });
  const rotations = useGetMacRotationsQuery(client.id, { pollingInterval: poll }).currentData?.results;
  const requests = useMemo(() => requestsQuery.currentData?.results ?? [], [requestsQuery.currentData]);
  const files = useMemo(() => filesQuery.currentData?.results ?? [], [filesQuery.currentData]);
  const deliveries = deliveriesQuery.currentData;
  const undecided = requests.some((row) => row.state === "pending" || row.state === "held");
  const delivering = (deliveries?.results ?? []).some((row) => row.state === "queued" || row.state === "running");
  useEffect(() => setPoll(undecided || delivering ? POLL_MS : 0), [undecided, delivering]);

  // the choice made on this screen and not recorded yet: null until the person changes the plan or a module
  // `from` is the package it started from, as it was then: a package can be edited meanwhile, in the tab "Manage this list" opens
  const [draft, setDraft] = useState<{ choice: string; features: string[]; from?: Package } | null>(null);
  const [applying, setApplying] = useState(false);
  const [details, setDetails] = useState(false);

  const chosenChoice = chosen?.package?.id ?? (chosen?.custom ? CUSTOM : "");
  const choice = draft?.choice ?? chosenChoice;
  const packageOf = (id: string) => packages?.find((item) => item.id === id);
  // a picked package is recorded as it is now, so that is what the switches show; a set the person changed stays theirs
  const picked = draft && draft.choice !== CUSTOM ? packageOf(draft.choice) : undefined;
  const live = deliveries?.confirmed ? files.find((file) => file.id === deliveries.confirmed?.file) : undefined;
  // with no package chosen the switches start from what the servers run, never from "nothing": a set built on an empty
  // list would take every module away from people who use them
  const running = runningOf(deliveries, filesQuery.currentData?.results);
  const start = chosen ? chosen.features : running.state === "known" ? choosableOf(running.modules, catalog) : [];
  const features = picked?.features ?? draft?.features ?? start;
  // what runs now, unchanged, is not a change; a custom set equal to it has nothing to apply
  const sameChoice = draft?.choice === chosenChoice || (!chosen && running.state === "known" && draft?.choice === CUSTOM);
  const dirty = draft !== null && (!sameChoice || !sameSet(features, start));
  const gone = draft !== null && draft.choice !== CUSTOM && packages !== undefined && !picked;
  const startedFrom = draft?.choice === CUSTOM && draft.from ? packageOf(draft.from.id) : undefined;
  const changedSince = startedFrom && !sameSet(startedFrom.features, draft!.from!.features) ? startedFrom : undefined;
  const runningQueries = [deliveriesQuery, filesQuery];
  const runningFailed = runningQueries.filter((query) => query.isError && !query.currentData);
  const reading = !chosen && runningFailed.length === 0 && runningQueries.some((query) => !query.currentData);
  const notKnown = !chosen && !draft && !reading && running.state === "unknown"; // a package picked here is a set of its own

  useEffect(() => { if (draft && !dirty && !applying) setDraft(null); }, [draft, dirty, applying]);

  // the package a module is "in plan" against: the chosen one, or the one a custom set started from
  const plan = choice === CUSTOM ? chosen?.package?.id ?? "" : choice; // "" is no plan: nothing is in it or out of it
  const anchor = packageOf(plan)?.features;
  const modules: CatalogFeature[] = catalog
    ? catalog.filter((feature) => feature.choosable)
    : features.map((key) => ({ key, label: key, description: "" }) as CatalogFeature);
  const offModules = modules.filter((feature) => !features.includes(feature.key));
  const missing = catalog ? missingRequirements(catalog, features) : [];
  const canEdit = canManage && !archived && catalog !== undefined && !reading && !notKnown;

  // recorded, with no request on its way, and short of modules that run now (a cancelled request leaves it so): the
  // switches show that choice, so the tab says what it would take away before anybody applies it
  const runningNow = running.state === "known" ? running.modules : [];
  const lost = chosen && requestsQuery.currentData && !undecided ? runningNow.filter((key) => !chosen.features.includes(key)) : [];
  const restorable = choosableOf(lost, catalog);
  const showLost = lost.length > 0 && (!draft || restorable.some((key) => !features.includes(key)));
  function goBack() {
    const runs = choosableOf(runningNow, catalog);
    // the package again only when what runs is that package as it is now; else a set of its own
    const same = [live?.package, chosen?.package?.id].map((id) => packageOf(id ?? "")).find((item) => item && sameSet(item.features, runs));
    setDraft({ choice: same?.id ?? CUSTOM, features: runs, from: same });
  }

  const startOf = choice === CUSTOM ? draft?.from : packageOf(choice); // what a set changed by hand starts from
  function pick(value: string) {
    if (value === CUSTOM) return setDraft({ choice: CUSTOM, features, from: startOf });
    const from = packageOf(value);
    setDraft(from ? { choice: value, features: from.features, from } : null); // not offered any more: it can only be the recorded one
  }
  function toggle(key: string, on: boolean) {
    const order = (catalog ?? []).map((feature) => feature.key);
    setDraft({ choice: CUSTOM, from: startOf, features: order.filter((candidate) => (candidate === key ? on : features.includes(candidate))) });
  }

  const options = [
    ...(packages ?? []).map((item) => ({ value: item.id, label: item.name })),
    ...(chosen?.package && !packageOf(chosen.package.id) ? [{ value: chosen.package.id, label: chosen.package.name }] : []),
    ...(gone && draft.choice !== chosen?.package?.id ? [{ value: draft.choice, label: draft.from?.name ?? "" }] : []),
    ...(notKnown ? [] : [{ value: CUSTOM, label: tx("A custom set") }]), // a custom set starts from the switches
  ];

  const newest = newestFile(files);
  const { phase, reason } = phaseOf(requests, newest, deliveries);
  const toDeliver = canSign && !archived ? deliverable(files, deliveries, owner) : undefined;
  const held = requests.filter((row) => row.state === "held");
  const shownRotation = rotations?.[0] && rotations[0].state !== "cancelled" ? rotations[0] : undefined;

  // chosen and recorded, but the newest signed file does not carry it (and no request is on its way)
  const unsigned = Boolean(chosen) && !undecided && filesQuery.currentData !== undefined && (
    !newest
    || chosen!.features.some((key) => !newest.enabled.includes(key))
    || (catalog !== undefined && newest.enabled.some((key) => catalog.find((feature) => feature.key === key)?.choosable && !chosen!.features.includes(key)))
  );
  const needsChoose = dirty || (Boolean(chosen?.outdated) && canManage);
  const canApply = !archived && (needsChoose ? canManage : canSign);
  const showBar = canApply && (needsChoose || unsigned);

  const status: Record<Phase, { tone: BadgeTone; text: string }> = {
    none: { tone: "neutral", text: tx("Not applied yet") },
    waiting: { tone: "warn", text: tx("Waiting for the signer") },
    held: { tone: "warn", text: tx("Held · state") },
    ready: { tone: "warn", text: tx("Signed, not sent yet") },
    applying: { tone: "blue", text: tx("Applying…") },
    live: { tone: "ok", text: tx("Live on the server") },
    failed: { tone: "bad", text: tx("Could not apply") },
    unknown: { tone: "warn", text: tx("Not known if it was applied") },
  };
  const here = status[phase];
  // what "Right now" is read from: one that failed or is on its way is not "not applied yet"
  const nowQueries = [requestsQuery, filesQuery, deliveriesQuery];
  const nowFailed = nowQueries.filter((query) => query.isError && !query.currentData);
  const nowWaiting = nowQueries.some((query) => !query.currentData);

  const after = (key: Phase, badge: ReactNode, text: string, last?: boolean) => (
    <div key={key} className={cn("flex items-center gap-3 pb-3", !last && "border-b border-line")}>
      {badge}<span className="ms-auto max-w-[180px] text-end text-[12px] leading-[1.35] text-t3 ar:text-[12.5px]">{text}</span>
    </div>
  );
  const extraNote: Partial<Record<Phase, string>> = {
    waiting: tx(WAITING[requests.find((row) => row.state === "pending")?.kind ?? "renewal"]),
    held: held.every(sentByItself)
      ? tx(hasNoServer(deliveries)
        ? "On hold. If no Owner cancels it, it is signed when the hold ends."
        : "On hold. If no Owner cancels it, it is signed when the hold ends and sent to the server by itself.")
      : tx("On hold. Any Owner can cancel it before it is signed."),
    ready: tx("Signed. Send it to the server to finish."),
    unknown: tx("No clear answer came from the server. It may have been applied."),
  };

  const planName = live ? (live.package_name ?? tx("A custom set")) : "—";
  const loaded = data !== undefined;

  return (
    <div className="flex flex-col gap-5">
      {(held.length > 0 || shownRotation) && (
        <div className="flex flex-col gap-3">
          {held.map((row) => <HeldBanner key={row.id} row={row} catalog={catalog} noServer={hasNoServer(deliveries)} />)}
          {shownRotation && <MacRotationStatus rotation={shownRotation} deliveries={deliveries} />}
        </div>
      )}
      <div className="grid grid-cols-1 items-start gap-6 min-[1360px]:grid-cols-[minmax(0,1fr)_340px]">
        <div className="flex min-w-0 flex-col gap-5">
          <Card title={tx("Plan and modules")} action={
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="compact" disabled={!canEdit || offModules.length === 0}>
                  <Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Add a module")}
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {offModules.map((feature) => (
                  <DropdownMenuItem key={feature.key} onSelect={() => toggle(feature.key, true)}>{tx(feature.label)}</DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          }>
            {failed.length > 0 ? (
              <QueryError title={tx("Could not load")} error={failed[0]!.error} retry={() => failed.forEach((query) => void query.refetch())} />
            ) : waiting ? (
              <div role="status" aria-busy="true" aria-label={tx("Loading")} className="flex flex-col gap-3.5">
                <Skeleton className="h-8 max-w-[420px] rounded-md" />
                {[0, 1, 2, 3].map((row) => <Skeleton key={row} className="h-7 rounded-md" />)}
              </div>
            ) : (<>
            <div className="max-w-[420px]">
              <FormField label={tx("Plan")} manage={<ManageListLink list="packages" />}>
                <SearchableSelect
                  label={tx("Plan")}
                  value={choice}
                  onValueChange={pick}
                  placeholder={tx("Choose a package")}
                  options={options}
                  disabled={!canManage || archived || !loaded || packages === undefined || reading}
                />
              </FormField>
            </div>
            {!chosen && !reading && data !== undefined && (!draft || running.state === "none") && (
              notKnown ? (
                <div className="flex flex-col gap-3">
                  <p className="m-0 text-meta leading-[1.65] text-t2">{tx("What runs on this client's servers now is not known, so its modules cannot be switched here.")}</p>
                  {runningFailed.length > 0 && <QueryError compact title={tx("Could not load")} error={runningFailed[0]!.error} retry={() => runningFailed.forEach((query) => void query.refetch())} />}
                </div>
              ) : running.state === "known" ? (
                <p className="m-0 text-meta leading-[1.65] text-t3">{tx("No package is chosen for this client. The switches show what runs on the server now.")}</p>
              ) : deliveries!.servers.length > 0 ? (
                <p className="m-0 text-meta leading-[1.65] text-t3">{tx("The panel has not sent these servers a features file yet. If they run an older one, its modules are not known here.")}</p>
              ) : null
            )}
            {showLost && (
              <div role="note" className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg bg-warn-tint px-3.5 py-2.5 text-[13px] leading-[1.65] text-warn-text">
                <span className="min-w-0 flex-1 basis-[260px]">
                  {fill("The recorded choice is not on the server. Applying it takes away: {modules}.", { modules: lost.map((key) => tx(featureLabel(catalog, key))).join(language === "ar" ? "، " : ", ") })}
                </span>
                {canEdit && restorable.length > 0 && <Button variant="secondary" size="compact" onClick={goBack}>{tx("Go back to what runs now")}</Button>}
              </div>
            )}
            {reading ? (
              <div role="status" aria-busy="true" aria-label={tx("Loading")} className="flex flex-col gap-3.5">
                {[0, 1, 2, 3].map((row) => <Skeleton key={row} className="h-7 rounded-md" />)}
              </div>
            ) : !notKnown && <div className="flex flex-col gap-3.5">
              {modules.map((feature, index) => {
                const on = features.includes(feature.key);
                const extra = on && anchor !== undefined && !anchor.includes(feature.key);
                return (
                  <div key={feature.key} className={cn("flex items-center gap-3", index > 0 ? "min-h-[45px] border-t border-line" : "min-h-[44px]")}>
                    <Switch checked={on} disabled={!canEdit} onCheckedChange={(next) => toggle(feature.key, next)} aria-label={tx(feature.label)} />
                    <div className="flex min-w-0 flex-col gap-0.5">
                      <span className="text-[13.5px] font-medium text-t1 ar:text-[14px]">{tx(feature.label)}</span>
                      {feature.description && <span className="text-[12px] text-t3 ar:text-[12.5px]">{tx(feature.description)}</span>}
                    </div>
                    <span className="ms-auto flex items-center gap-2.5">
                      {!plan ? null
                        : extra ? <StatusBadge tone="blue">{tx("Extra for this client")}</StatusBadge>
                        : on ? <StatusBadge>{tx("In plan")}</StatusBadge>
                        : <StatusBadge>{tx("Not in plan")}</StatusBadge>}
                    </span>
                  </div>
                );
              })}
            </div>}
            {gone && <p role="alert" className="text-[12.5px] text-bad">{fill("The package {name} is not offered any more. Pick another one.", { name: draft.from?.name ?? "" })}</p>}
            {changedSince && (
              <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg bg-soft px-3.5 py-2.5 text-meta leading-[1.65] text-t2">
                <span className="min-w-0">{fill("The package {name} changed while you were choosing. The modules here are still your own set.", { name: changedSince.name })}</span>
                <Button variant="secondary" size="compact" className="ms-auto" onClick={() => pick(changedSince.id)}>{tx("Pick it again")}</Button>
              </div>
            )}
            {missing.length > 0 && (
              <p role="alert" className="text-[12.5px] text-bad">
                {tx("Some modules need others that are off:")} {missing.map((key) => tx(catalog?.find((feature) => feature.key === key)?.label ?? key)).join(", ")}.
              </p>
            )}
            </>)}
          </Card>
          {showBar && (
            <div className="flex flex-wrap items-center gap-3 rounded-xl border border-line px-[18px] py-3.5">
              <StatusBadge tone="warn" dot>{tx("Changes not applied yet")}</StatusBadge>
              <span className="ms-auto flex items-center gap-2">
                <Button variant="ghost" disabled={!dirty} onClick={() => setDraft(null)}>{tx("Discard")}</Button>
                <Button disabled={gone || (missing.length > 0 && dirty)} onClick={() => setApplying(true)}>{tx("Apply")}</Button>
              </span>
            </div>
          )}
        </div>
        <div className="grid min-w-0 grid-cols-1 items-start gap-5 min-[900px]:grid-cols-2 min-[1360px]:grid-cols-1">
          <Card title={tx("Right now")}>
            <div className="flex flex-col">
              <Row first label={tx("Plan")}><span className="text-[13.5px] font-medium text-t1 ar:text-[14px]">{planName}</span></Row>
              <Row label={tx("Modules on")}><Mono className="text-[13px] text-t1">{live ? live.enabled.length : "—"}</Mono></Row>
              <Row label={tx("Status")}>
                {nowFailed.length > 0 ? <QueryError compact title={tx("Could not load")} error={nowFailed[0]!.error} retry={() => nowFailed.forEach((query) => void query.refetch())} />
                  : nowWaiting ? <span className="text-meta text-t3">…</span>
                  : <StatusBadge tone={here.tone} dot>{here.text}</StatusBadge>}
              </Row>
            </div>
            {chosen?.outdated && canManage && (
              <div className="flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-meta leading-[1.65] text-t2">
                <Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0 text-t3" />
                {tx("The plan was updated by Khatwa. Press Apply to give this client the new modules.")}
              </div>
            )}
          </Card>
          <Card title={tx("What you see after Apply")}>
            <div className="flex flex-col gap-3">
              {extraNote[phase] && after(phase, <StatusBadge tone={here.tone} dot>{here.text}</StatusBadge>, extraNote[phase]!)}
              {after("applying", <StatusBadge tone="blue" dot>{tx("Applying…")}</StatusBadge>, tx("Takes a few seconds. You can leave the page."))}
              {after("live", <StatusBadge tone="ok" dot><Check aria-hidden="true" strokeWidth={2} className="size-3" />{tx("Live on the server")}</StatusBadge>, tx("Students already see the change."))}
              {after("failed", <StatusBadge tone="bad" dot>{tx("Could not apply")}</StatusBadge>, phase === "failed" && reason ? tx(reason) : tx("Plain reason and a Try again button."), true)}
              <div className="flex gap-2">
                {toDeliver && (phase === "failed" || phase === "unknown" || phase === "ready") ? (
                  <DeliverDialog file={toDeliver.file} clientName={client.name} servers={toDeliver.servers} variant="secondary" size="compact"
                    label={phase !== "ready" ? tx("Try again · rule") : undefined} />
                ) : (
                  <Button variant="secondary" size="compact" disabled>{tx("Try again · rule")}</Button>
                )}
              </div>
            </div>
          </Card>
          <PoweredByCard client={client} />
          {owner && (
            <section className="rounded-xl border border-line">
              <Button variant="ghost" aria-expanded={details} onClick={() => setDetails(!details)}
                className="h-auto w-full justify-start gap-3 rounded-xl px-[18px] py-3.5 font-normal hover:bg-transparent">
                <ChevronRight aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5 text-t3 rtl:rotate-180", details && "rotate-90 rtl:rotate-90")} />
                <span className="flex min-w-0 flex-1 flex-col gap-1 text-start">
                  <span className="flex items-center gap-2 text-[13.5px] font-medium text-t1 ar:text-[14px]">{tx("Technical details")}<StatusBadge>{tx("Owners")}</StatusBadge></span>
                  <span className="whitespace-normal text-[12px] leading-[1.4] text-t3 ar:text-[12.5px]">{tx("Signing, file version, hashes")}</span>
                </span>
              </Button>
            </section>
          )}
        </div>
      </div>
      {owner && details && (
        <div className="rounded-xl border border-line p-[18px]">
          <FeaturesFileSection clientId={client.id} clientName={client.name} archived={archived} lifted />
        </div>
      )}
      {applying && (
        <ApplyDialog open onOpenChange={setApplying} clientId={client.id} needsChoose={needsChoose} dirty={dirty} draft={draft && { choice: draft.choice, features }}
          canManage={canManage} canSign={canSign} catalog={catalog} />
      )}
    </div>
  );
}
