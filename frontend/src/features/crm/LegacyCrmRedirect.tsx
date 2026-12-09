import { Navigate, useLocation, useParams } from "react-router";

/**
 * `/crm` and `/crm/<id>`, the paths from before "Prospects" became "Leads", go to `/crm/leads[/<id>]` with the same
 * query, so old links and bookmarks still land. It grants nothing: the target route checks the permission again.
 */
export function LegacyCrmRedirect() {
  const { id } = useParams();
  const { search } = useLocation();
  return <Navigate to={`/crm/leads${id ? `/${encodeURIComponent(id)}` : ""}${search}`} replace />;
}
