import { Search, Settings } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ds/Kbd";
import { BrandMark } from "@/components/brand/BrandMark";
import type { Me } from "@/lib/api/api";
import { useT } from "@/i18n";
import { PRODUCT_LABEL } from "@/lib/brand";

import { HOME_ITEM, NAV_GROUPS, OVERVIEW_ITEM, type NavGroup, settingsPages, visibleNavGroups } from "./navigation";
import { searchShortcut } from "./searchShortcut";
import { SidebarItem } from "./SideBarItem";
import { UserMenu } from "./UserMenu";

/**
 * The sidebar: it has no fill (it sits on the app background), 232 px wide. The brand, the search pill, the entries by
 * group, then Settings and the signed-in user at the bottom. The same content fills the drawer on a narrow screen.
 */
export function SidebarContent({ me, groups = NAV_GROUPS, counts, extras, bell, onSearch, onNavigate }: {
  me: Me;
  groups?: NavGroup[];
  /** A count beside an entry, by its path (My follow-ups: my due and overdue follow-ups). */
  counts?: Record<string, { value: number; label: string }>;
  /** More under an entry, by its path (Leads: its sub-lists with their counts). */
  extras?: Record<string, ReactNode>;
  /** The follow-ups bell, beside the brand, for those who may see follow-ups. */
  bell?: ReactNode;
  onSearch: () => void;
  /** After a link is followed (closes the drawer). */
  onNavigate?: () => void;
}) {
  const { t } = useT();
  const visibleGroups = visibleNavGroups(me, groups);
  const adminPages = visibleGroups.find((group) => group.id === "admin")?.items ?? [];
  // Settings opens the first Settings page this person may open (Roles, Staff, then Finance settings), else the first
  // Admin page (the audit log).
  const settings = settingsPages(me, groups);
  const firstSettingsPage = settings[0] ?? adminPages[0];
  return (
    <div className="flex h-full flex-col gap-px px-2.5 py-3.5">
      <div className="flex items-center justify-between gap-2 pb-3.5 pt-1.5">
        <Link to="/" onClick={onNavigate} aria-label={PRODUCT_LABEL} className="flex min-w-0 items-center gap-[9px] rounded-md px-2.5">
          <BrandMark sidebar />
        </Link>
        {bell}
      </div>
      <Button type="button" variant="ghost" onClick={onSearch} aria-label={t("shell.searchOpen")}
        className="mb-3.5 h-[30px] w-full justify-start gap-2 bg-nav-active px-2.5 text-nav font-normal text-t3-canvas hover:bg-nav-active hover:text-t1">
        <Search aria-hidden="true" className="size-3.5" strokeWidth={1.75} />
        <span>{t("shell.search")}</span>
        <Kbd className="ms-auto border-0 bg-transparent p-0 text-kbd text-t3-canvas">{searchShortcut()}</Kbd>
      </Button>
      <nav id="main-nav" aria-label={t("shell.navLabel")} className="flex min-h-0 flex-1 flex-col gap-px overflow-y-auto">
        <section className="flex flex-col gap-px">
          <SidebarItem item={HOME_ITEM} onNavigate={onNavigate} />
          <SidebarItem item={OVERVIEW_ITEM} onNavigate={onNavigate} />
        </section>
        {visibleGroups.map((group) => (
          <section key={group.id} aria-labelledby={`nav-group-${group.id}`} className="flex flex-col gap-px">
            <h2 id={`nav-group-${group.id}`} className="px-2.5 pb-1.5 pt-[18px] text-chip font-medium text-t3-canvas">{t(group.labelKey)}</h2>
            {group.items.map((item) => (
              <Fragment key={item.to}>
                <SidebarItem item={item} count={counts?.[item.to]} onNavigate={onNavigate} />
                {extras?.[item.to]}
              </Fragment>
            ))}
          </section>
        ))}
        {firstSettingsPage ? (
          <div className="mt-auto pt-2">
            <SidebarItem item={{ labelKey: "nav.settings", to: firstSettingsPage.to, icon: Settings }} matches={settings.map((page) => page.to)} onNavigate={onNavigate} />
          </div>
        ) : null}
      </nav>
      <div className="mt-1">
        <UserMenu me={me} />
      </div>
    </div>
  );
}
