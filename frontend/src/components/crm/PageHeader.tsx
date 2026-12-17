import type { ReactNode } from "react";
import { useLocation } from "react-router";

import { groupOfPath } from "@/components/layout/navigation";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

interface IProps {
  title: ReactNode;
  /** The lead under the title: one line saying what the page shows. */
  subtitle?: ReactNode;
  /** The small line above the title; by default the sidebar group the page belongs to ("Finance"). */
  eyebrow?: ReactNode;
  /** Page-level buttons at the end of the title line (36 px: `size="page"`). */
  actions?: ReactNode;
  /** The heading level of the title (2 under the shell's own landmarks; a page with no other heading above it passes 1). */
  level?: 1 | 2;
  className?: string;
}

/**
 * The v3 page header (DS_V3_SPEC.md): an eyebrow, the 34 px/600 title, an optional lead and the page's actions. It has no
 * banner, no picture and no colour: the page is a white panel and the title sits on it.
 */
export const PageHeader = ({ title, subtitle, eyebrow, actions, level = 2, className }: IProps) => {
  const Heading = `h${level}` as const;
  const { t } = useT();
  const { pathname } = useLocation();
  const group = groupOfPath(pathname);
  const label = eyebrow ?? (group ? t(group.labelKey) : null);
  return (
    <header className={cn("mb-7 flex flex-wrap items-end gap-4", className)}>
      <div className="flex min-w-0 flex-col gap-2.5">
        {label ? <span className="text-eyebrow font-medium uppercase tracking-eyebrow text-t3 en:font-mono">{label}</span> : null}
        <Heading className="m-0 text-title font-semibold tracking-title text-t1">{title}</Heading>
        {subtitle ? <p className="m-0 text-lead text-t3">{subtitle}</p> : null}
      </div>
      {actions ? <div className="ms-auto flex items-center gap-2">{actions}</div> : null}
    </header>
  );
};
