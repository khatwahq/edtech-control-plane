import { SearchX } from "lucide-react";
import { Link } from "react-router";

import { visibleNavGroups } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";

import { PageMessage } from "./PageMessage";

/** An address with no page, inside the shell: the way back, and up to four pages this person may open (the sidebar's own rules). */
export function NotFoundPage() {
  const me = useMe();
  const { t } = useT();
  const pages = visibleNavGroups(me).flatMap((group) => group.items).filter(({ to }) => to !== "/").slice(0, 4);
  return (
    <PageMessage icon={SearchX} title={t("page.notFound.title")} text={t("page.notFound.text")}>
      <div className="flex flex-wrap justify-center gap-2 pt-2">
        <Button asChild><Link to="/">{t("page.backToToday")}</Link></Button>
        {window.history.length > 1 && <Button variant="secondary" onClick={() => window.history.back()}>{t("page.notFound.goBack")}</Button>}
      </div>
      {pages.length > 0 && (
        <nav aria-label={t("page.notFound.pages")} className="mt-5 grid w-full grid-cols-2 gap-2.5">
          {pages.map(({ to, labelKey, icon: Icon }) => (
            <Link key={to} to={to} className="flex items-center gap-2.5 rounded-xl border border-line px-3.5 py-3 text-[13px] font-medium text-t1 hover:bg-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <Icon aria-hidden="true" strokeWidth={1.75} className="size-4 flex-none text-t3" />{t(labelKey)}
            </Link>
          ))}
        </nav>
      )}
    </PageMessage>
  );
}
