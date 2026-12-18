import { NavLink, Outlet } from "react-router";

import { settingsPages } from "@/components/layout/navigation";
import { Card, CardContent } from "@/components/ui/card";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

import { PageHeader } from "./PageHeader";

/**
 * The Settings area (the CRM's pages/settings/Settings.tsx): the Admin pages in a content card, with a left menu of the
 * ones this person may open. A route layout: its pages render in the Outlet, with the signed-in user passed on.
 */
export function SettingsLayout() {
  const me = useMe();
  const { t } = useT();
  const menuItems = settingsPages(me);
  // Someone with no Admin page gets the page's own "no access" answer, without an empty Settings frame around it.
  if (!menuItems.length) return <Outlet context={me} />;

  return (
    <section className="container min-w-0">
      <PageHeader title="Settings" />

      {/* Outer wrapper card */}
      <Card className="mt-6 border border-gray-200 dark:border-gray-700 shadow-sm">
        <CardContent className="p-3 md:p-6">
          {/* Below md the menu stacks above the content as a row of tabs that scrolls sideways; from md it is the left menu. */}
          <div className="flex flex-col gap-4 md:flex-row md:gap-6 md:min-h-[600px]">
            {/* Sidebar Card */}
            <Card className="w-full min-w-0 md:w-64 md:flex-shrink-0 border border-gray-200 dark:border-gray-700 shadow-sm bg-white dark:bg-gray-900">
              <CardContent className="p-3">
                <nav aria-label="Settings" className="flex flex-row gap-1 overflow-x-auto md:flex-col md:overflow-visible">
                  {menuItems.map((item) => {
                    const Icon = item.icon;
                    return (
                      <NavLink
                        key={item.to}
                        to={item.to}
                        className={({ isActive }) =>
                          cn(
                            "flex flex-shrink-0 items-center gap-3 whitespace-nowrap px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-200 ease-in-out",
                            isActive
                              ? "bg-primary-strong text-primary-foreground shadow-md shadow-primary/25"
                              : "text-gray-600 dark:text-gray-300 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-gray-100",
                          )
                        }
                      >
                        <Icon className="w-4 h-4 flex-shrink-0" />
                        <span className="truncate">{t(item.labelKey)}</span>
                      </NavLink>
                    );
                  })}
                </nav>
              </CardContent>
            </Card>

            {/* Content Card */}
            <Card className="flex-1 min-w-0 border border-gray-200 dark:border-gray-700 shadow-sm relative">
              <CardContent className="p-4 md:p-6 h-full">
                <Outlet context={me} />
              </CardContent>
            </Card>
          </div>
        </CardContent>
      </Card>
    </section>
  );
}
