import { Check, ExternalLink, FolderOpen, Pencil, Phone } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import { brandEditors, onboardReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { FormField, TextControl } from "@/components/ui/form-field";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { HEX } from "@/features/onboarding/brandFields";
import { clientBrandPath } from "@/features/onboarding/brandEditApi";
import {
  type OnboardingDetail, assetUrl, useGetOnboardingQuery, useGetOnboardingsQuery, useSaveBrandMutation,
} from "@/features/onboarding/onboardingApi";
import { useT } from "@/i18n";
import type { ApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "../fleetApi";
import { failureText } from "./brandText";
import { Card, NotAvailable } from "./parts";

/** The empty field's hint: the shape of a colour. */
const HEX_HINT = ["#", "------"].join("");

/** A usable colour the person typed or the server holds: the swatch and the preview show it, nothing else does. */
const usable = (value: string) => (HEX.test(value) ? value : undefined);

function sizeText(bytes: number): string {
  return bytes < 1024 ? `${bytes} B` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/** The board's Request brand files: no backend yet, so it stays in place, disabled, with a short "Soon" hint. */
function RequestButton() {
  const tx = useBoardText();
  return (
    <Button variant="secondary" size="compact" disabled title={tx("Soon")}>
      <Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Request brand files")}
    </Button>
  );
}

/** The board's top row: Brand and Interface (the Interface view has no data yet, so it is locked) and the one-line description. */
function ViewRow({ clientId, editsBrand }: { clientId: string; editsBrand: boolean }) {
  const tx = useBoardText();
  return (
    <div className="mb-6 flex flex-wrap items-center gap-3">
      <SegmentedControl label={tx("Brand")} className="[&>button]:h-[22px]" value="brand" onValueChange={() => undefined}
        options={[{ value: "brand", label: tx("Brand") }, { value: "interface", label: <span title={tx("Soon")} className="cursor-not-allowed">{tx("Interface")}</span> }]} />
      <span className="text-meta text-t3">{tx("Logo and colours, plus how the student platform looks and starts.")}</span>
      {editsBrand && (
        <Button variant="secondary" size="compact" asChild className="ms-auto">
          <Link to={clientBrandPath(clientId)}><Pencil aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Edit brand")}</Link>
        </Button>
      )}
    </div>
  );
}

/** One swatch that is also the colour picker: a native colour input laid over it, invisible. */
function Swatch({ value, label, disabled, onPick }: { value: string; label: string; disabled: boolean; onPick: (value: string) => void }) {
  const shown = usable(value);
  return (
    <label className={cn("relative size-8 shrink-0 overflow-hidden rounded-lg border bg-soft", shown ? "border-line" : "border-dashed border-line-panel", !disabled && "cursor-pointer")} style={{ backgroundColor: shown }}>
      <input type="color" aria-label={label} disabled={disabled} className="absolute inset-0 size-full cursor-pointer opacity-0 disabled:cursor-default"
        value={shown && shown.length === 7 ? shown : ""} onChange={(event) => onPick(event.target.value)} />
    </label>
  );
}

/** The swatch and the hex field; FormField hands its id and aria props to this one child, which passes them on to the input. */
function ColourInput({ value, pickLabel, editable, onChange, ...aria }: {
  value: string; pickLabel: string; editable: boolean; onChange: (value: string) => void; id?: string; "aria-describedby"?: string; "aria-invalid"?: boolean;
}) {
  return (
    <div className="flex items-center gap-2">
      <Swatch value={value} label={pickLabel} disabled={!editable} onPick={onChange} />
      <TextControl mono value={value} placeholder={HEX_HINT} maxLength={7} spellCheck={false} autoComplete="off" readOnly={!editable}
        onChange={(event) => onChange(event.target.value.trim())} {...aria} />
    </div>
  );
}

/** Primary and accent. Saved into the onboarding draft (the server checks them again and names a colour that reads badly). */
function ColoursCard({ detail, canSave }: { detail: OnboardingDetail; canSave: boolean }) {
  const tx = useBoardText();
  const { language } = useT();
  const [save, saving] = useSaveBrandMutation();
  const [primary, setPrimary] = useState(detail.brand.color_primary);
  const [accent, setAccent] = useState(detail.brand.color_accent);
  const [failure, setFailure] = useState<string | null>(null);
  const dirty = primary !== detail.brand.color_primary || accent !== detail.brand.color_accent;
  const complete = (value: string) => value === "" || HEX.test(value);
  const editable = canSave && !detail.brand_done;
  // a server note about a colour is shown until the person edits that colour
  const problem = (name: "color_primary" | "color_accent", value: string) => (value === detail.brand[name] ? detail.problems[name]?.[0] : undefined);

  async function onSave() {
    setFailure(null);
    const values = {
      ...(primary !== detail.brand.color_primary && { color_primary: primary }),
      ...(accent !== detail.brand.color_accent && { color_accent: accent }),
    };
    const result = await save({ id: detail.id, version: detail.version, values });
    if ("error" in result && result.error) {
      setFailure(failureText(result.error as ApiError, tx, language));
    }
  }

  const field = (name: "Primary" | "Accent", key: "color_primary" | "color_accent", value: string, set: (value: string) => void) => (
    <FormField label={tx(`${name} · rule`)} error={problem(key, value)}>
      <ColourInput value={value} pickLabel={`${tx(`${name} · rule`)}: ${tx("Pick a colour")}`} editable={editable} onChange={set} />
    </FormField>
  );

  return (
    <Card title={tx("Colours")} action={<Button size="compact" disabled={!editable || !dirty || !complete(primary) || !complete(accent) || saving.isLoading} onClick={() => void onSave()}>{tx("Save colours")}</Button>}>
      <div className="grid grid-cols-2 gap-4">
        {field("Primary", "color_primary", primary, setPrimary)}
        {field("Accent", "color_accent", accent, setAccent)}
      </div>
      {failure && <div role="alert" className="text-[12px] text-bad ar:text-[12.5px]">{failure}</div>}
      <div className="mt-3 text-[12px] leading-[1.6] text-t3 ar:text-[12.5px]">
        {editable ? tx("Pick from the colour picker or paste a hex. The panel checks contrast on white and dark before saving.")
          : tx("The colours of a finished brand change through Edit brand.")}
      </div>
    </Card>
  );
}

function FileRow({ icon: Icon, name, hint, state, first, waiting }: {
  icon: typeof FolderOpen; name: string; hint: ReactNode; state: "done" | "waiting" | "notset"; first: boolean; waiting: string;
}) {
  const tx = useBoardText();
  return (
    <div className={cn("flex items-center gap-3", first ? "min-h-[44px]" : "min-h-[45px] border-t border-line")}>
      <span className="flex size-8 shrink-0 items-center justify-center rounded-[9px] bg-soft"><Icon aria-hidden="true" strokeWidth={1.75} className="size-4 text-t2" /></span>
      <div className="flex min-w-0 flex-col gap-0.5"><span className="text-[13.5px] font-medium text-t1">{name}</span><span title={typeof hint === "string" ? hint : undefined} className="truncate text-[12px] text-t3">{hint}</span></div>
      <span className="ms-auto flex max-w-[50%] items-center gap-2.5">
        {state === "done" ? <StatusBadge tone="ok" dot>{tx("Done")}</StatusBadge>
          : state === "waiting" ? <StatusBadge tone="warn" dot>{waiting}</StatusBadge>
          : <StatusBadge>{tx("Not set")}</StatusBadge>}
      </span>
    </div>
  );
}

function BrandView({ client, detail, canSave }: { client: ClientDetail; detail: OnboardingDetail; canSave: boolean }) {
  const tx = useBoardText();
  const { logo } = detail.assets;
  const primary = usable(detail.brand.color_primary);
  const accent = usable(detail.brand.color_accent);
  const name = detail.brand.name_primary;
  const coloursDone = Boolean(primary && accent);
  const fullName = [name, detail.brand.name_accent].filter(Boolean).join(" ");
  const waiting = `${tx("Waiting for")} ${client.name}`;
  const logoHint = logo.present ? [logo.suffix.replace(/^\./, "").toUpperCase(), sizeText(logo.size)].filter(Boolean).join(" · ") : tx("SVG or PNG.");
  return (
    <div className="grid grid-cols-1 items-start gap-6 min-[1360px]:grid-cols-[minmax(0,1fr)_380px]">
      <div className="flex min-w-0 flex-col gap-5">
        <Card title={tx("Brand files")} action={<RequestButton />}>
          <FileRow first icon={FolderOpen} name={tx("Logo")} hint={logoHint} state={logo.present ? "done" : "waiting"} waiting={waiting} />
          <FileRow first={false} icon={Pencil} name={tx("Colours")} hint={tx("Primary and accent.")} state={coloursDone ? "done" : "waiting"} waiting={waiting} />
          <FileRow first={false} icon={Check} name={tx("Platform name")} hint={fullName || client.name} state={name ? "done" : "waiting"} waiting={waiting} />
          <FileRow first={false} icon={ExternalLink} name={tx("Domain")} hint={client.domain || tx("Not set")} state={client.domain ? "done" : "notset"} waiting={waiting} />
        </Card>
        <ColoursCard key={detail.version} detail={detail} canSave={canSave} />
      </div>
      <Card title={tx("Preview")}>
        <div className="flex flex-col gap-3 rounded-lg border border-line bg-soft p-[18px]">
          <div className="flex items-center gap-2.5">
            {logo.present
              ? <img src={`${assetUrl(detail.id, "logo")}?v=${detail.version}`} alt="" className="size-[29px] rounded-[7px] object-contain" />
              : <span className="size-[29px] rounded-[7px] border border-dashed border-line-panel" />}
            <span className="min-w-0 truncate text-[14px] font-semibold text-t1">
              {name || client.name}
              {detail.brand.name_accent && <span style={{ color: accent }}> {detail.brand.name_accent}</span>}
            </span>
          </div>
          <span className="h-2.5 w-[60%] rounded-[5px] bg-track" />
          <span className="h-2.5 w-[40%] rounded-[5px] bg-track" style={{ backgroundColor: accent }} />
          <span className={cn("h-8 w-[122px] rounded-[7px] border border-dashed border-line-panel", primary && "border-solid border-transparent")} style={{ backgroundColor: primary }} />
        </div>
        <div className="mt-2.5 text-[12px] text-t3 ar:text-[12.5px]">
          {logo.present && coloursDone ? tx("A sketch of the login page with this logo and these colours.") : tx("Shows the real login page once the logo and colours arrive.")}
        </div>
      </Card>
    </div>
  );
}

/**
 * The Brand & look tab: the client's brand files, colours and a login preview, from its onboarding row (the same data as the
 * Brand step). Needs `clients.onboard` to read it; `clients.brand.edit` adds the Edit brand link to the existing brand page.
 * A client with no onboarding row gets a plain sentence. The board's Request brand files and Interface view have no backend yet.
 */
export function BrandTab({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const me = useMe();
  const readsOnboarding = onboardReaders.some((key) => hasPermission(me, key));
  const editsBrand = brandEditors.some((key) => hasPermission(me, key));
  const list = useGetOnboardingsQuery(undefined, { skip: !readsOnboarding });
  const rowId = list.currentData?.results.find((row) => row.client.id === client.id)?.id;
  const detail = useGetOnboardingQuery(rowId ?? "", { skip: !rowId });

  const plain = (sentence: string) => (
    <><ViewRow clientId={client.id} editsBrand={editsBrand} /><Card title={tx("Brand files")} action={<RequestButton />}><NotAvailable>{sentence}</NotAvailable></Card></>
  );
  if (!readsOnboarding) return plain(tx("Brand files are shown to the people who onboard clients."));
  if (list.error) return <QueryError title={tx("The brand could not be loaded")} error={list.error} retry={list.refetch} />;
  if (!list.currentData) return <Spinner />;
  if (!rowId) return plain(tx("No brand setup has been started for this client."));
  if (detail.error) return <QueryError title={tx("The brand could not be loaded")} error={detail.error} retry={detail.refetch} />;
  if (!detail.currentData) return <Spinner />;
  return <><ViewRow clientId={client.id} editsBrand={editsBrand} /><BrandView client={client} detail={detail.currentData} canSave={readsOnboarding} /></>;
}
