import { Search, SlidersHorizontal } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ds/Kbd";
import { BrandMark } from "@/components/brand/BrandMark";
import type { Me } from "@/lib/api/api";
import { useT } from "@/i18n";
import { PRODUCT_LABEL } from "@/lib/brand";

import { AUDIT_PATH, settingsPages, sidebarItem, visibleNavItems, visibleSidebar } from "./navigation";
import { searchShortcut } from "./searchShortcut";
import { SidebarItem } from "./SideBarItem";
import { UserMenu } from "./UserMenu";

type Count = { value: number; label: string };

/**
 * The sidebar (Panel v2 shell): it has no fill (it sits on the app background), 232 px wide. The brand, the search pill, Today
 * and the Inbox, a Workspace and a Fleet group, then the Audit log, Settings and the signed-in user at the bottom. The same
 * content fills the drawer on a narrow screen.
 */
export function SidebarContent({ me, counts, onSearch, onNavigate }: {
  me: Me;
  /** A count beside an entry, by its path (the Inbox, Clients, Leads, Servers, My follow-ups); nothing at 0 or while unknown. */
  counts?: Record<string, Count | undefined>;
  onSearch: () => void;
  /** After a link is followed (closes the drawer). */
  onNavigate?: () => void;
}) {
  const { t } = useT();
  const sections = visibleSidebar(me);
  const audit = sidebarItem(AUDIT_PATH);
  const auditOpen = audit && visibleNavItems(me, [audit]).length > 0;
  // Settings opens the first Settings page this person may open (Roles, Staff, Pipeline, then the finance Settings), else
  // the audit log.
  const settings = settingsPages(me);
  const firstSettingsPage = settings[0] ?? (auditOpen ? audit : undefined);
  return (
    <div className="flex h-full flex-col gap-px px-2.5 py-3.5">
      <Link to="/" onClick={onNavigate} aria-label={PRODUCT_LABEL} className="flex items-center gap-[9px] rounded-md px-2.5 pb-[21px] pt-1.5">
        <BrandMark sidebar />
      </Link>
      <Button type="button" variant="ghost" onClick={onSearch} aria-label={t("shell.searchOpen")}
        className="mb-2.5 h-[30px] w-full justify-start gap-2 bg-track px-2.5 text-nav font-normal text-t3-canvas hover:bg-track hover:text-t1">
        <Search aria-hidden="true" className="size-3.5" strokeWidth={1.75} />
        <span>{t("shell.search")}</span>
        <Kbd className="ms-auto">{searchShortcut()}</Kbd>
      </Button>
      <nav id="main-nav" aria-label={t("shell.navLabel")} className="flex min-h-0 flex-1 flex-col gap-px overflow-y-auto">
        {sections.map((section) => (
          section.labelKey ? (
            <section key={section.id} aria-labelledby={`nav-group-${section.id}`} className="flex flex-col gap-px">
              <h2 id={`nav-group-${section.id}`} className="px-2.5 pb-1.5 pt-[18px] text-chip font-medium leading-[normal] text-t3-canvas">{t(section.labelKey)}</h2>
              {section.items.map((item) => <SidebarItem key={item.to} item={item} count={counts?.[item.to]} onNavigate={onNavigate} />)}
            </section>
          ) : (
            <div key={section.id} className="flex flex-col gap-px">
              {section.items.map((item) => <SidebarItem key={item.to} item={item} count={counts?.[item.to]} onNavigate={onNavigate} />)}
            </div>
          )
        ))}
        <div className="mt-auto flex flex-col gap-px pt-2">
          {auditOpen ? <SidebarItem item={audit} onNavigate={onNavigate} /> : null}
          {firstSettingsPage ? (
            <SidebarItem item={{ labelKey: "nav.settings", to: firstSettingsPage.to, icon: SlidersHorizontal }} matches={settings.map((page) => page.to)} onNavigate={onNavigate} />
          ) : null}
        </div>
      </nav>
      <div className="mt-1.5">
        <UserMenu me={me} />
      </div>
    </div>
  );
}
