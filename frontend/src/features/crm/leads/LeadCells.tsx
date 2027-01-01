import { ArrowDown, ArrowUp, ArrowUpDown, MessageCircle, NotebookPen, Phone, UserPlus, Users } from "lucide-react";
import { Link } from "react-router";

import { Num } from "@/components/ds/Num";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import { cairoDayOf, cairoToday, formatClock, formatDayTimeIn, formatInstantDayShortIn, formatDaysAgoIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { ContactField, Prospect, Stage } from "../crmApi";
import { initials } from "../format";
import { PRIORITY, actionLook, leadPath, nextLook, stageLook } from "./leadLook";
import type { ShownContact } from "./useShownContacts";

const DASH = <span className="text-t3">—</span>;
const LINK = "h-auto rounded-none border-0 p-0 text-[11.5px] font-medium text-primary-text hover:bg-transparent hover:underline";
const ACTION_ICON = { call: Phone, whatsapp: MessageCircle, meeting: Users, demo: Users, note: NotebookPen } as const;

export function LeadName({ prospect }: { prospect: Prospect }) {
  return (
    <span className="flex min-w-0 flex-col items-start gap-0.5">
      <Link to={leadPath(prospect)} dir="auto" className="max-w-full truncate text-[13px] font-semibold leading-[1.55] text-t1 hover:underline">{prospect.name}</Link>
      {prospect.brand_name && <span dir="auto" className="max-w-full truncate text-[11.5px] leading-[1.55] text-t3">{prospect.brand_name}</span>}
    </span>
  );
}

/** The number, hidden until asked for; asking is recorded on the lead. The WhatsApp button shows the WhatsApp number. */
export function LeadPhone({ prospect, shown, canShow, onShow }: { prospect: Prospect; shown?: ShownContact; canShow: boolean; onShow: (field: ContactField) => void }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  if (!prospect.phone_masked) return DASH;
  const value = shown?.value;
  return (
    <span className="flex min-w-0 items-center gap-2">
      <span className="flex min-w-0 flex-col items-start gap-0.5">
        <Num className={cn("whitespace-nowrap font-mono text-[11.5px]", value ? "select-all text-t1" : "text-t2")}>{value ?? prospect.phone_masked}</Num>
        {value ? <span className="text-[11.5px] leading-[1.55] text-t3">{tx("Logged")}</span>
          : canShow && <Button type="button" variant="ghost" className={LINK} aria-label={fill("Show the phone of {name}", { name: prospect.name })} onClick={() => onShow("phone")}>{tx("Show · control")}</Button>}
        {shown?.error && <span role="alert" className="whitespace-normal text-[11.5px] leading-[1.4] text-bad">{tx(shown.error)}</span>}
      </span>
      {canShow && prospect.has_whatsapp && <Button type="button" variant="secondary" size="icon" className="size-7 flex-none" title={tx("Show the WhatsApp number")} aria-label={fill("Show the WhatsApp number of {name}", { name: prospect.name })} onClick={() => onShow("whatsapp")}><MessageCircle aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>}
    </span>
  );
}

export function LeadStage({ prospect, stages }: { prospect: Prospect; stages: Stage[] | undefined }) {
  const tx = useBoardText();
  const stage = stages?.find((one) => one.slug === prospect.stage);
  const { tone, dot } = stageLook(stage);
  return <span className="flex min-w-0"><StatusBadge tone={tone} dot={dot} className="max-w-full"><span dir="auto" className="truncate">{tx(stage?.name ?? prospect.stage)}</span></StatusBadge></span>;
}

export function LeadNext({ prospect }: { prospect: Prospect }) {
  const tx = useBoardText();
  const { language } = useT();
  if (!prospect.next_follow_up) return DASH;
  const { when, where, title, tone, late } = nextLook(prospect.next_follow_up, language, tx);
  return (
    <span className="flex min-w-0 flex-col items-start gap-0.5">
      <span className={cn("whitespace-nowrap text-[12.5px] font-semibold leading-[1.55]", tone)}>{when}</span>
      <span className={cn("flex max-w-full gap-1 whitespace-nowrap text-[11.5px] leading-[1.55]", late ? "text-bad" : "text-t3")}>{where && <span className="flex-none">{where}{title && " · "}</span>}{title && <span dir="auto" className="min-w-0 truncate">{title}</span>}</span>
    </span>
  );
}

export function LeadAction({ prospect }: { prospect: Prospect }) {
  const tx = useBoardText();
  const { language } = useT();
  const action = prospect.last_action;
  if (prospect.never_contacted && !action) return <span className="flex"><StatusBadge tone="warn" dot>{tx("Never contacted")}</StatusBadge></span>;
  if (!action) return DASH;
  const { text, tone } = actionLook(action);
  const Icon = ACTION_ICON[action.kind as keyof typeof ACTION_ICON] ?? NotebookPen;
  return (
    <span className="flex min-w-0 flex-col items-start gap-0.5">
      <span className="flex max-w-full items-center gap-1.5"><Icon aria-hidden="true" strokeWidth={1.75} className="size-3.5 flex-none text-t3" /><StatusBadge tone={tone}>{tx(text === "Held" ? "Held · control" : text)}</StatusBadge></span>
      <span className="max-w-full truncate text-[11.5px] leading-[1.55] text-t3">{formatDaysAgoIn(action.at, new Date(), language)}</span>
    </span>
  );
}

export function LeadSaid({ prospect }: { prospect: Prospect }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const action = prospect.last_action;
  if (!action) {
    const day = cairoDayOf(prospect.created_at);
    const when = day === cairoToday() ? `${tx("today · section")}${language === "ar" ? "،" : ","} ${formatDayTimeIn(formatClock(prospect.created_at), language)}` : formatDaysAgoIn(prospect.created_at, new Date(), language).replace("Yesterday", "yesterday");
    return <span className="text-[12.5px] text-t3">{fill("Came in {when}", { when })}</span>;
  }
  return (
    <span className="flex min-w-0 flex-col items-start gap-0.5">
      {action.text ? <span dir="auto" className="max-w-full truncate text-[12.5px] leading-[1.55] text-t1">{action.text}</span> : DASH}
      {action.more && <Link to={leadPath(prospect)} aria-label={fill("Show more about {name}", { name: prospect.name })} className="text-[11.5px] font-medium text-primary-text hover:underline">{tx("Show more")}</Link>}
    </span>
  );
}

export function LeadPriority({ prospect }: { prospect: Prospect }) {
  const tx = useBoardText();
  const { text, dot, className } = PRIORITY[prospect.priority] ?? PRIORITY.medium;
  return <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-[11.5px]"><span aria-hidden="true" className={cn("size-1.5 flex-none rounded-full", dot)} /><span className={className}>{tx(text)}</span></span>;
}

export function LeadOwner({ prospect }: { prospect: Prospect }) {
  const tx = useBoardText();
  if (!prospect.assignee) {
    return <span className="flex items-center gap-2 whitespace-nowrap text-[12px] font-medium text-bad"><span aria-hidden="true" className="flex size-[26px] flex-none items-center justify-center rounded-full border-[1.5px] border-dashed border-bad"><UserPlus strokeWidth={1.75} className="size-3" /></span>{tx("Unassigned")}</span>;
  }
  const name = prospect.assignee_name ?? "";
  return <span className="flex min-w-0 items-center gap-2 text-[12px] text-t2"><span aria-hidden="true" className="flex size-[26px] flex-none items-center justify-center rounded-full bg-track text-[11px] font-semibold">{initials(name)}</span><span dir="auto" className="truncate">{name}</span></span>;
}

export function LeadCreated({ prospect }: { prospect: Prospect }) {
  const { language } = useT();
  return <span className="whitespace-nowrap text-[12px] text-t3">{formatInstantDayShortIn(prospect.created_at, language)}</span>;
}

export function SortMark({ on }: { on: "ascending" | "descending" | "none" }) {
  const Icon = on === "ascending" ? ArrowUp : on === "descending" ? ArrowDown : ArrowUpDown;
  return <Icon aria-hidden="true" strokeWidth={1.75} className={cn("size-[11px]", on === "none" ? "opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100" : "text-t2")} />;
}
