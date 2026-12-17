import { ServerCrash } from "lucide-react";
import { Navigate, Outlet, useLocation } from "react-router";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Spinner } from "@/components/ui/spinner";
import { useT } from "@/i18n";
import { useGetMeQuery } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";
import { signedInRefresh } from "@/lib/api/signOutBroadcast";
import { loginPathFor } from "@/lib/safeNext";

function isUnauthenticated(error: unknown): boolean {
  return typeof error === "object" && error !== null && (error as Partial<ApiError>).status === 401;
}

/**
 * The protected layout's gate. Who the user is, and what they may do, comes from the server (`GET /api/me/`), never
 * from anything stored in the browser. Only a 401 sends the user to the login page (with a safe `next`); any other
 * failure (server error, network) shows an error state with a retry, so an outage never looks like a sign-out.
 */
export function RequireAuth() {
  const { t } = useT();
  const location = useLocation();
  // Asked again when the tab comes back into focus (and every minute where another tab's sign-out cannot reach this
  // one): a session ended elsewhere is found, and the 401 takes the tab to the login page, which empties the cache.
  const { data: me, error, isLoading, isFetching, refetch } = useGetMeQuery(undefined, signedInRefresh());

  if (isLoading) {
    return (
      <div className="grid min-h-screen place-items-center" role="status" aria-label={t("auth.session.checking")}>
        <Spinner />
      </div>
    );
  }
  if (isUnauthenticated(error)) {
    return <Navigate to={loginPathFor(location.pathname + location.search)} replace />;
  }
  if (error || !me) {
    return (
      <main className="grid min-h-screen place-items-center p-6">
        <EmptyState
          icon={ServerCrash}
          title={t("auth.session.notAnswering")}
          description={t("auth.session.notChecked")}
          action={
            <Button variant="outline" onClick={() => void refetch()} disabled={isFetching}>
              {t("common.tryAgain")}
            </Button>
          }
        />
      </main>
    );
  }
  return <Outlet context={me} />;
}
