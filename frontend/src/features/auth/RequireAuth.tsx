import { Navigate, Outlet, useLocation } from "react-router";

import { Spinner } from "@/components/ui/spinner";
import { useGetMeQuery } from "@/lib/api/api";
import { loginPathFor } from "@/lib/safeNext";

/**
 * The protected layout's gate. Who the user is, and what they may do, comes from the server (`GET /api/me/`), never
 * from anything stored in the browser. Any failure sends the user to the login page with a safe `next`.
 */
export function RequireAuth() {
  const location = useLocation();
  const { data: me, isLoading, isError } = useGetMeQuery();

  if (isLoading) {
    return (
      <div className="grid min-h-screen place-items-center" role="status" aria-label="Checking your session">
        <Spinner />
      </div>
    );
  }
  if (isError || !me) {
    return <Navigate to={loginPathFor(location.pathname + location.search)} replace />;
  }
  return <Outlet context={me} />;
}
