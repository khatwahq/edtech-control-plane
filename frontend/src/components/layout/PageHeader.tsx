import type { ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { Link } from "react-router";

import { Num } from "@/components/ds/Num";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

/**
 * The three page headers of the Panel v2 shell (design DS-4): Home (the approved Today header), List and Detail.
 * One primary button at the end of a header, never more; every header is a flex row that mirrors in Arabic.
 */
export function HomeHeader({ eyebrow, title, lead, actions, className }: { eyebrow: ReactNode; title: ReactNode; lead: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex items-end gap-4", className)}>
      <div className="flex flex-col gap-2.5">
        <span className="font-mono text-[11.5px] font-medium uppercase en:tracking-[0.08em] text-t3">{eyebrow}</span>
        <h1 className="m-0 text-[34px] font-semibold leading-[1.05] en:tracking-[-0.035em] text-t1">{title}</h1>
        <p className="m-0 text-[15px] leading-[1.7] text-t3">{lead}</p>
      </div>
      {actions && <div className="ms-auto flex gap-2">{actions}</div>}
    </div>
  );
}

export function ListHeader({ title, count, note, actions, className }: { title: ReactNode; count?: number; /** A few words beside the title. */ note?: ReactNode; actions?: ReactNode; className?: string }) {
  return (
    <div className={cn("flex flex-wrap items-center gap-3.5", className)}>
      <h1 className="m-0 text-[28px] ar:text-[26px] font-semibold leading-[1.3] en:tracking-[-0.03em] text-t1">{title}</h1>
      {count !== undefined && <Num className="font-mono text-[14px] text-t3">{count}</Num>}
      {note && <span className="text-[12.5px] text-t3">{note}</span>}
      {actions && <div className="ms-auto flex items-center gap-2">{actions}</div>}
    </div>
  );
}

export function DetailHeader({ crumbs, avatar, title, meta, actions, tabs, className }: {
  crumbs: { label: string; to?: string }[];
  avatar: ReactNode;
  title: ReactNode;
  meta: ReactNode;
  actions?: ReactNode;
  tabs?: ReactNode;
  className?: string;
}) {
  const tx = useBoardText();
  return (
    <div className={cn("flex flex-col gap-4", className)}>
      <nav aria-label={tx("Breadcrumb")} className="flex items-center gap-1.5 text-[12.5px] leading-[normal] text-t3">
        {crumbs.map((crumb, index) => (
          <span key={crumb.label} className="flex items-center gap-1.5">
            {index > 0 && <ChevronRight aria-hidden="true" strokeWidth={1.75} className="size-3 rtl:rotate-180" />}
            {crumb.to ? <Link to={crumb.to} className="hover:text-t1">{crumb.label}</Link> : <span className="text-t2">{crumb.label}</span>}
          </span>
        ))}
      </nav>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-track text-[15px] font-semibold text-t2">{avatar}</span>
        <div className="flex min-w-0 flex-1 basis-[230px] flex-col gap-[7px]">
          <h1 className="m-0 break-words text-[24px] font-semibold leading-[1.3] en:tracking-[-0.025em] text-t1">{title}</h1>
          <div className="flex flex-wrap items-center gap-2 [&>*]:leading-[normal]">{meta}</div>
        </div>
        {actions && <div className="ms-auto flex flex-wrap gap-2 max-[640px]:ms-0">{actions}</div>}
      </div>
      {tabs}
    </div>
  );
}
