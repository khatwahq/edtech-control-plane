import { RotateCw, TriangleAlert } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";

import { PageMessage } from "./PageMessage";

/**
 * A route's error boundary (React Router `errorElement`). It says something went wrong and offers a way back. It never
 * shows the error itself (a message or a stack can carry server text or data); the browser console keeps it. It reads
 * nothing from the session, so it also works on the sign-in pages.
 */
export function RouteErrorPage() {
  const { t } = useT();
  return (
    <PageMessage icon={TriangleAlert} title={t("page.error.title")} text={t("page.error.text")}>
      <div className="flex flex-wrap justify-center gap-2 pt-2">
        <Button asChild><Link to="/">{t("page.backToToday")}</Link></Button>
        <Button variant="secondary" onClick={() => window.location.reload()}><RotateCw aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{t("page.error.reload")}</Button>
      </div>
    </PageMessage>
  );
}
