import { PanelLeft, PanelRight, Search, SlidersHorizontal } from "lucide-react";
import { Fragment, useEffect, useRef } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ds/Kbd";
import { BrandMark } from "@/components/brand/BrandMark";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import type { Me } from "@/lib/api/api";
import { useT } from "@/i18n";
import { PRODUCT_LABEL } from "@/lib/brand";

import { settingsPages, visibleSidebar } from "./navigation";
import { searchShortcut } from "./searchShortcut";
import { SidebarItem } from "./SideBarItem";
import { UserMenu } from "./UserMenu";

type Count = { value: number; label: string };

/**
 * The sidebar (Panel v2 shell): it has no fill (it sits on the app background), 232 px wide. The brand, the search pill, Today
 * and the Inbox, a Workspace and a Fleet group, then Settings and the signed-in user at the bottom. The same
 * content fills the drawer on a narrow screen.
 */
export function SidebarContent({ me, counts, onSearch, onNavigate, rail = false, onRail }: {
  me: Me;
  /** Closed to a 60 px rail of icons (CRM boards 70 to 74); never in the drawer. */
  rail?: boolean;
  /** Opens or closes the sidebar; without it there is no button (the drawer). */
  onRail?: (rail: boolean) => void;
  /** A count beside an entry, by its path (the Inbox, Clients, Leads, Servers, My follow-ups); nothing at 0 or while unknown. */
  counts?: Record<string, Count | undefined>;
  onSearch: () => void;
  /** After a link is followed (closes the drawer). */
  onNavigate?: () => void;
}) {
  const { t, dir } = useT();
  const sections = visibleSidebar(me);
  // Settings opens the first Settings page this person may open (Roles, Staff, Pipeline, the finance Settings, the Audit log).
  const settings = settingsPages(me);
  const firstSettingsPage = settings[0];
  // The button changes place with the sidebar: the keyboard stays on it.
  const toggle = useRef<HTMLButtonElement>(null);
  const turned = useRef(false);
  useEffect(() => { if (turned.current) toggle.current?.focus(); turned.current = false; }, [rail]);
  const ToggleIcon = dir === "rtl" ? PanelRight : PanelLeft;
  const toggleButton = onRail && (
    <Button ref={toggle} type="button" variant="ghost" size="bare" aria-label={t(rail ? "shell.openSidebar" : "shell.closeSidebar")} aria-expanded={!rail} aria-controls="main-nav"
      onClick={() => { turned.current = true; onRail(!rail); }} className={rail ? "size-9 rounded-md p-0" : "size-7 rounded-md p-0"}>
      <ToggleIcon aria-hidden="true" strokeWidth={1.75} className="size-4 text-t3" />
    </Button>
  );
  const side = dir === "rtl" ? "left" : "right";
  if (rail) {
    return (
      <TooltipProvider delayDuration={150}>
        <div className="flex h-full flex-col items-center gap-0.5 pb-3.5 pt-4">
          <Link to="/" aria-label={PRODUCT_LABEL} className="mb-2 flex h-[30px] items-start rounded-md"><BrandMark sidebar showLabel={false} className="h-[22px] w-4" /></Link>
          {toggleButton && <Tooltip content={t("shell.openSidebar")} side={side}>{toggleButton}</Tooltip>}
          <Tooltip content={t("shell.search")} side={side}>
            <Button type="button" variant="ghost" size="bare" onClick={onSearch} aria-label={t("shell.searchOpen")} className="h-[34px] w-9 rounded-lg p-0"><Search aria-hidden="true" className="size-4 text-t3" strokeWidth={1.75} /></Button>
          </Tooltip>
          <nav id="main-nav" aria-label={t("shell.navLabel")} className="flex min-h-0 w-full flex-1 flex-col items-center gap-0.5 overflow-y-auto pt-0.5">
            {sections.map((section, index) => (
              <Fragment key={section.id}>
                {index > 0 && <span aria-hidden="true" className="my-2 h-px w-5 flex-none bg-line-panel" />}
                <div role="group" aria-label={section.labelKey ? t(section.labelKey) : undefined} className="flex flex-col items-center gap-0.5">
                  {section.items.map((item) => <SidebarItem key={item.to} rail item={item} matches={item.alsoActive} count={counts?.[item.to]} />)}
                </div>
              </Fragment>
            ))}
            {firstSettingsPage && <div className="mt-auto"><SidebarItem rail item={{ labelKey: "nav.settings", to: firstSettingsPage.to, icon: SlidersHorizontal }} matches={settings.map((page) => page.to)} /></div>}
          </nav>
          <div className="mt-1.5"><UserMenu me={me} rail /></div>
        </div>
      </TooltipProvider>
    );
  }
  return (
    <div className="flex h-full flex-col gap-px px-2.5 py-3.5">
      <div className="flex items-start justify-between pe-1">
        <Link to="/" onClick={onNavigate} aria-label={PRODUCT_LABEL} className="block rounded-md px-2.5 pb-3.5 pt-1.5 leading-[normal]">
          <BrandMark sidebar className="inline align-baseline" />
        </Link>
        {toggleButton}
      </div>
      <Button type="button" variant="ghost" onClick={onSearch} aria-label={t("shell.searchOpen")}
        className="mb-2.5 h-[30px] w-full justify-start gap-2 bg-track px-2.5 text-[13px] font-normal leading-[normal] text-t3-canvas hover:bg-track hover:text-t1">
        <Search aria-hidden="true" className="size-3.5" strokeWidth={1.75} />
        <span>{t("shell.search")}</span>
        <Kbd className="ms-auto">{searchShortcut()}</Kbd>
      </Button>
      <nav id="main-nav" aria-label={t("shell.navLabel")} className="flex min-h-0 flex-1 flex-col gap-px overflow-y-auto">
        {sections.map((section) => (
          section.labelKey ? (
            <section key={section.id} aria-labelledby={`nav-group-${section.id}`} className="flex flex-col gap-px">
              <h2 id={`nav-group-${section.id}`} className="px-2.5 pb-1.5 pt-[18px] text-[11.5px] font-medium !leading-[normal] text-t3-canvas">{t(section.labelKey)}</h2>
              {section.items.map((item) => <SidebarItem key={item.to} item={item} matches={item.alsoActive} count={counts?.[item.to]} onNavigate={onNavigate} />)}
            </section>
          ) : (
            <div key={section.id} className="flex flex-col gap-px">
              {section.items.map((item) => <SidebarItem key={item.to} item={item} matches={item.alsoActive} count={counts?.[item.to]} onNavigate={onNavigate} />)}
            </div>
          )
        ))}
        <div className="mt-auto flex flex-col gap-px">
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
